"""Explicit local eSCL PDF acquisition; no import, OCR or document filing."""
import concurrent.futures
import errno
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import socket
import ssl
import time
from urllib.parse import urlsplit
import uuid
import subprocess
import threading
import base64
import xml.etree.ElementTree as ET

SCAN = 'http://schemas.hp.com/imaging/escl/2011/05/03'
PWG = 'http://www.pwg.org/schemas/2010/12/sm'
LIMIT = 50 * 1024 * 1024
_discovered = {}
_discover_until = 0
_challenges = {}
_configuration_lock = threading.RLock()
_discovery_lock = threading.Lock()
_recovery_lock = threading.Lock()
_discovery_ok = False
_DISCOVERY = r'''
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$ErrorActionPreference='Stop'
$items=@(Get-PnpDevice -PresentOnly | Where-Object {$_.InstanceId -like 'SWD\Escl\*'} | ForEach-Object {
 $d=$_; $properties=@(Get-PnpDeviceProperty -InstanceId $d.InstanceId -ErrorAction SilentlyContinue)
 $container=[string]($properties | Where-Object {$_.KeyName -eq 'DEVPKEY_Device_ContainerId'} | Select-Object -First 1 -ExpandProperty Data)
 $urls=@($properties | Where-Object {$_.Data -is [string] -and $_.Data -match '^https://.*/eSCL$'} | ForEach-Object {$_.Data})
 foreach($u in $urls){@{endpoint=$u;name=$d.FriendlyName;instance=$d.InstanceId;container=$container}}
})
ConvertTo-Json -InputObject $items -Compress
'''
_CERTIFICATE = r'''
param([string]$Address,[int]$Port)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;using System.Net.Sockets;using System.Net.Security;using System.Security.Cryptography.X509Certificates;
public static class DocPilotInspectCertificate {
 public static string[] Inspect(string address,int port){string[] result=null;using(var client=new TcpClient()){if(!client.ConnectAsync(address,port).Wait(5000))throw new Exception("Connexion expirée");using(var tls=new SslStream(client.GetStream(),false,(sender,certificate,chain,errors)=>{var c=new X509Certificate2(certificate);result=new string[]{Convert.ToBase64String(c.Export(X509ContentType.Cert)),c.GetNameInfo(X509NameType.DnsName,false),c.Subject,c.NotBefore.ToUniversalTime().ToString("O"),c.NotAfter.ToUniversalTime().ToString("O")};return false;})){tls.ReadTimeout=5000;tls.WriteTimeout=5000;try{tls.AuthenticateAsClient(address);}catch{}}}if(result==null)throw new Exception("Certificat inaccessible");return result;}
}
'@
$r=[DocPilotInspectCertificate]::Inspect($Address,$Port)
ConvertTo-Json -InputObject @{der=$r[0];hostname=$r[1];subject=$r[2];valid_from=$r[3];valid_until=$r[4]} -Compress
'''
ET.register_namespace('scan', SCAN)
ET.register_namespace('pwg', PWG)


def settings_a4():
    root = ET.Element(f'{{{SCAN}}}ScanSettings')
    def add(parent, ns, key, value):
        ET.SubElement(parent, f'{{{ns}}}{key}').text = str(value)
    add(root, PWG, 'Version', '2.9')
    add(root, SCAN, 'Intent', 'Document')
    regions = ET.SubElement(root, f'{{{PWG}}}ScanRegions')
    region = ET.SubElement(regions, f'{{{PWG}}}ScanRegion')
    for key, value in [('ContentRegionUnits', 'escl:ThreeHundredthsOfInches'),
                       ('Height', 3508), ('Width', 2480), ('XOffset', 0), ('YOffset', 0)]:
        add(region, PWG, key, value)
    for ns, key, value in [(PWG, 'InputSource', 'Platen'), (SCAN, 'ColorMode', 'RGB24'),
                           (PWG, 'DocumentFormat', 'application/pdf'),
                           (SCAN, 'XResolution', 200), (SCAN, 'YResolution', 200)]:
        add(root, ns, key, value)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def job_path(location, endpoint):
    target, base = urlsplit(location), urlsplit(endpoint)
    if target.scheme and target.scheme != 'https':
        raise ValueError('Le travail impose une connexion non chiffrée.')
    if target.netloc and (target.hostname, target.port or 443) != (base.hostname, base.port or 443):
        raise ValueError('Le travail indique une autre destination.')
    prefix = base.path.rstrip('/') + '/ScanJobs/'
    if (not target.path.startswith(prefix) or not target.path[len(prefix):]
            or target.query or target.fragment or target.username or target.password
            or '%' in target.path or '\\' in target.path
            or any(part in ('.', '..') for part in target.path.split('/'))):
        raise ValueError('Chemin du travail inattendu.')
    return target.path.rstrip('/')


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, context, address, fingerprint, timeout=60):
        super().__init__(host, port=port, context=context, timeout=timeout)
        self.address, self.fingerprint = address, fingerprint

    def connect(self):
        raw = socket.create_connection((self.address, self.port), min(self.timeout, 5))
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            actual = hashlib.sha256(self.sock.getpeercert(binary_form=True)).hexdigest()
            if actual != self.fingerprint:
                self.sock.close()
                raise ssl.SSLError('Le certificat du scanner a changé.')
            self.sock.settimeout(self.timeout)
        except BaseException:
            raw.close()
            raise


class PreflightUnavailable(ConnectionError):
    """A network failure before any scan job was submitted."""


def network_unavailable(error):
    return (isinstance(error, (TimeoutError, ConnectionError))
            or getattr(error, 'winerror', None) in {10050, 10051, 10060, 10061, 10064, 10065}
            or error.errno in {errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT})


class Scanner:
    def __init__(self, endpoint, address, certificate, fingerprint):
        self.endpoint = endpoint.rstrip('/')
        parsed = urlsplit(self.endpoint)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment
                or not parsed.path.endswith('/eSCL')):
            raise ValueError('Adresse HTTPS eSCL invalide.')
        ipaddress.ip_address(address)
        self.address, self.host, self.port = address, parsed.hostname, parsed.port or 443
        self.path = parsed.path
        self.fingerprint = fingerprint.replace(':', '').lower()
        if len(self.fingerprint) != 64 or any(c not in '0123456789abcdef' for c in self.fingerprint):
            raise ValueError('Empreinte SHA256 invalide.')
        der = Path(certificate).read_bytes()
        if hashlib.sha256(der).hexdigest() != self.fingerprint:
            raise ValueError('Le certificat fourni ne correspond pas à l’empreinte approuvée.')
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))

    def request(self, method, path, body=None, timeout=60):
        conn = PinnedConnection(self.host, self.port, self.context, self.address, self.fingerprint, timeout)
        try:
            conn.request(method, path, body=body,
                         headers={'Content-Type': 'text/xml'} if body is not None else {})
            response = conn.getresponse()
            data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError('Réponse trop volumineuse.')
            return response.status, {k.lower(): v for k, v in response.getheaders()}, data
        finally:
            conn.close()

    def read_xml(self, resource):
        code, _, data = self.request('GET', self.path + '/' + resource, timeout=8)
        if code != 200:
            raise RuntimeError(f'{resource} : HTTP {code}')
        if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
            raise ValueError('Déclarations XML non acceptées.')
        return ET.fromstring(data)

    def probe(self):
        caps, status = self.read_xml('ScannerCapabilities'), self.read_xml('ScannerStatus')
        return {'model': caps.findtext(f'{{{PWG}}}MakeAndModel'),
                'state': status.findtext(f'{{{PWG}}}State'),
                'pdf': any(e.text == 'application/pdf' for e in caps.findall(
                    f'.//{{{SCAN}}}PlatenInputCaps//{{{PWG}}}DocumentFormat'))}

    def scan(self, output_dir):
        folder = Path(output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        # Fail on a non-writable destination before acquiring a page.
        temporary = folder / ('escl-' + uuid.uuid4().hex + '.tmp')
        destination = temporary.with_suffix('.pdf')
        try:
            with temporary.open('xb') as output:
                try:
                    caps = self.read_xml('ScannerCapabilities')
                    status = self.read_xml('ScannerStatus')
                except OSError as error:
                    if not network_unavailable(error):
                        raise
                    raise PreflightUnavailable() from error
                platen = caps.find(f'{{{SCAN}}}Platen/{{{SCAN}}}PlatenInputCaps')
                if platen is None or not self.supports_a4_pdf(platen):
                    raise ValueError('PDF A4 couleur 200 dpi sur vitre non annoncé par le scanner.')
                if status.findtext(f'{{{PWG}}}State') != 'Idle':
                    raise RuntimeError('Scanner occupé : aucun travail lancé.')
                code, headers, _ = self.request('POST', self.path + '/ScanJobs', settings_a4())
                if code != 201:
                    raise RuntimeError(f'Création du travail : HTTP {code}')
                location = job_path(headers.get('location', ''), self.endpoint)
                code, headers, data = self.request('GET', location + '/NextDocument')
                if (code != 200 or headers.get('content-type', '').split(';')[0].strip() != 'application/pdf'
                        or not data.startswith(b'%PDF-') or b'%%EOF' not in data[-4096:]):
                    raise RuntimeError(f'PDF complet non reçu : HTTP {code}. Travail : {location}')
                output.write(data)
            temporary.rename(destination)
        finally:
            temporary.unlink(missing_ok=True)
        # Release only the job created by this acquisition, after preserving its PDF.
        # Some devices keep the session reserved until a client closes the job.
        cleanup = None
        try:cleanup, _, _ = self.request('DELETE', location)
        except (OSError, ValueError):pass
        return {'output': str(destination.resolve()), 'bytes': len(data), 'format': 'A4', 'dpi': 200,
                'cleanup_status': cleanup}

    @staticmethod
    def supports_a4_pdf(platen):
        if int(platen.findtext(f'{{{SCAN}}}MaxWidth', '0')) < 2480 or int(platen.findtext(f'{{{SCAN}}}MaxHeight', '0')) < 3508:
            return False
        for profile in platen.findall(f'.//{{{SCAN}}}SettingProfile'):
            formats = [e.text for e in profile.findall(f'.//{{{PWG}}}DocumentFormat')]
            colors = [e.text for e in profile.findall(f'.//{{{SCAN}}}ColorMode')]
            resolutions = profile.findall(f'.//{{{SCAN}}}DiscreteResolution')
            if ('application/pdf' in formats and 'RGB24' in colors and any(
                    r.findtext(f'{{{SCAN}}}XResolution') == '200' and
                    r.findtext(f'{{{SCAN}}}YResolution') == '200' for r in resolutions)):
                return True
        return False


def saved_records(folder):
    try:
        records = json.loads((Path(folder)/'escl-connections.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [record for record in records if isinstance(record, dict)] if isinstance(records, list) else []


def record_id(record):
    current = connection_id(record['endpoint'], record['address'])
    stable = record.get('id')
    if isinstance(stable, str) and stable.startswith('escl-api:') and len(stable) == len(current):
        if all(char in '0123456789abcdef' for char in stable.removeprefix('escl-api:')):
            return stable
    return current


def save_records(folder, records):
    path = Path(folder)/'escl-connections.json'
    staged = path.with_suffix('.tmp')
    try:
        staged.write_text(json.dumps(records), encoding='utf-8')
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def connections(folder):
    """Only explicitly provisioned scanner certificates are trusted."""
    result = {}
    for record in saved_records(folder)[:32]:
        try:
            endpoint, address, fingerprint = (record[k] for k in ('endpoint', 'address', 'sha256'))
            if not all(isinstance(v, str) for v in (endpoint, address, fingerprint)):
                continue
            fingerprint = fingerprint.replace(':', '').lower()
            if len(fingerprint) != 64 or any(c not in '0123456789abcdef' for c in fingerprint):
                continue
            certificate = Path(folder)/'certificates'/(fingerprint+'.der')
            scanner = Scanner(endpoint, address, certificate, fingerprint)
            result[record_id(record)] = dict(record, scanner=scanner, name=str(record.get('name', 'Scanner réseau'))[:100])
        except (KeyError, OSError, ValueError):
            continue
    return result


def display_address(address, port):
    return f'[{address}]:{port}' if ':' in address else f'{address}:{port}'


def devices(folder, preferred=None, refresh=False):
    trusted = connections(folder)
    found, ok = discovery(refresh)
    reachable = None
    if isinstance(preferred, str) and preferred in trusted:
        changed, reachable = reconcile(folder, preferred, trusted, found if ok else {})
        if changed:
            trusted = connections(folder)
    items = []
    for device, record in trusted.items():
        address = display_address(record['address'], record['scanner'].port)
        present = connection_id(record['endpoint'], record['address']) in found
        verified = reachable if device == preferred else None
        detected = True if present and ok or verified else None
        if not detected and ok and verified is False:
            detected = False
        items.append(device_item(device, record, address, True, detected, verified))
        found.pop(connection_id(record['endpoint'], record['address']), None)
    for device, record in found.items():
        # A previous stable selection can occupy the ID of an old endpoint after rebinding.
        if device in trusted:
            continue
        address = display_address(record['address'], urlsplit(record['endpoint']).port or 443)
        items.append(device_item(device, record, address, False, True if ok else None))
    return items, ok


def device_item(device, record, address, approved, detected, reachable=None):
    label = f"{record['name']} · API directe · PDF A4 · vitre · {address}"
    if detected is False:
        label += ' · non détecté'
    elif reachable is False:
        label += ' · connexion indisponible'
    elif not approved:
        label += ' · à approuver'
    return dict(id=device, name=record['name'], backend='escl', approved=approved,
                label=label, address=address, detected=detected,
                available=False if detected is False or reachable is False else None, connection='HTTPS eSCL')


def verifies_pin(scanner, address, port):
    connection = PinnedConnection(scanner.host, port, scanner.context, address, scanner.fingerprint, timeout=2)
    try:
        connection.connect()
        return True
    except OSError:
        return False
    finally:
        connection.close()


def windows_identity(record):
    return {(field, value) for field in ('instance', 'container')
            if isinstance(value := record.get(field), str) and value}


def reconcile(folder, device, trusted, found):
    previous = trusted[device]
    occupied = {connection_id(record['endpoint'], record['address']) for record in trusted.values()}
    identity = windows_identity(previous)
    candidates = [record for key, record in found.items() if key not in occupied and key not in trusted
                  and (not identity or not windows_identity(record) or identity & windows_identity(record))]
    if not _recovery_lock.acquire(blocking=False):
        return False, None
    try:
        scanner = previous['scanner']
        if verifies_pin(scanner, scanner.address, scanner.port):
            return False, True
        if len(candidates) > 8:
            return False, False
        matching = matching_pins(scanner, candidates)
        if not matching:
            resolved = dns_candidates(previous)
            matching = matching_pins(scanner, [record for record in resolved
                                     if connection_id(record['endpoint'], record['address']) not in occupied])
        if len(matching) != 1:
            return False, False
        try:
            changed = rebind(folder, device, previous, matching[0])
        except OSError:
            return False, False
        return changed, changed
    finally:
        _recovery_lock.release()


def matching_pins(scanner, candidates):
    if not candidates:
        return []
    def matches(record):
        return verifies_pin(scanner, record['address'], urlsplit(record['endpoint']).port or 443)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        return [record for record, matched in zip(candidates, pool.map(matches, candidates)) if matched]


def dns_candidates(previous):
    scanner = previous['scanner']
    host = scanner.host
    if not host or len(host) > 253 or any(char not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-' for char in host):
        return []
    try:
        ipaddress.ip_address(host)
        return []
    except ValueError:
        pass
    script = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); " + (
        "ConvertTo-Json -InputObject @(Resolve-DnsName -Name '%s' -QuickTimeout -ErrorAction SilentlyContinue | "
        "Where-Object IPAddress | Select-Object -ExpandProperty IPAddress -Unique) -Compress" % host
    )
    try:
        addresses = powershell(script, timeout=3)
        if not isinstance(addresses, list):
            return []
        records = []
        for address in addresses[:8]:
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                continue
            if public_or_invalid(ip):
                continue
            records.append(dict(endpoint=previous['endpoint'], address=str(ip), name=previous['name'],
                                instance=previous.get('instance'), container=previous.get('container')))
        return records
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def rebind(folder, device, previous, replacement):
    scanner = previous['scanner']
    port = urlsplit(replacement['endpoint']).port or 443
    with _configuration_lock:
        records = saved_records(folder)
        for record in records:
            try:
                same = record_id(record) == device and all(record[key] == previous[key] for key in ('address', 'endpoint', 'sha256'))
            except (KeyError, TypeError, ValueError):
                continue
            if same:
                new_key = connection_id(replacement['endpoint'], replacement['address'])
                if any(key != device and connection_id(item['endpoint'], item['address']) == new_key
                       for key, item in connections(folder).items()):
                    return False
                record.update(id=device, name=replacement['name'], address=replacement['address'],
                              endpoint=f'https://{scanner.host}:{port}{scanner.path}',
                              instance=replacement.get('instance', ''), container=replacement.get('container', ''))
                save_records(folder, records)
                return True
    return False


def connection_id(endpoint, address):
    url = urlsplit(endpoint)
    identity = address+':'+str(url.port or 443)+url.path.rstrip('/')
    return 'escl-api:'+hashlib.sha256(identity.encode()).hexdigest()[:24]


def powershell(script, arguments=(), timeout=20):
    import os
    env=dict(os.environ)
    env['PSModulePath']=str(Path(env.get('SystemRoot', r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/Modules')
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script,*arguments],
                          env=env,capture_output=True,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise ValueError('Détection réseau ou certificat indisponible.')
    return json.loads(result.stdout.decode('utf-8-sig').strip())


def discovery(refresh=False):
    global _discover_until, _discovered, _discovery_ok
    with _discovery_lock:
        if not refresh and time.monotonic() < _discover_until:
            return dict(_discovered), _discovery_ok
        try:
            records = powershell(_DISCOVERY, timeout=8)
            if isinstance(records, dict):
                records = [records]
            if not isinstance(records, list):
                raise ValueError('Inventaire des scanners invalide.')
            _discovered = parse_inventory(records)
            _discovery_ok = True
        except (OSError, ValueError, subprocess.TimeoutExpired):
            _discovery_ok = False
        _discover_until = time.monotonic() + (20 if _discovery_ok else 4)
        return dict(_discovered), _discovery_ok


def parse_inventory(records):
    found = {}
    for record in records[:64]:
        try:
            endpoint = record['endpoint']
            parsed = urlsplit(endpoint)
            ip = ipaddress.ip_address(parsed.hostname)
            if public_or_invalid(ip):
                continue
            if (parsed.scheme != 'https' or parsed.path != '/eSCL' or parsed.username is not None
                    or parsed.query or parsed.fragment):
                continue
            key = connection_id(endpoint, str(ip))
            name = str(record.get('name') or 'Scanner réseau')[:100]
            try:
                container = uuid.UUID(record.get('container', ''))
                container = str(container) if container.int else ''
            except (AttributeError, TypeError, ValueError):
                container = ''
            found[key] = dict(endpoint=endpoint, address=str(ip), name=name,
                              instance=str(record.get('instance') or '').casefold(), container=container)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return found


def public_or_invalid(ip):
    scope = getattr(ip, 'scope_id', None)
    return (not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_multicast
            or scope and not (scope.isascii() and scope.isdecimal()))


def certificate_challenge(folder, device):
    trusted = connections(folder).get(device)
    if trusted:
        device = connection_id(trusted['endpoint'], trusted['address'])
    found, ok = discovery()
    record = found.get(device) if ok else None
    if record is None:raise ValueError('Scanner API non détecté par Windows.')
    port=urlsplit(record['endpoint']).port or 443
    # This callback rejects the handshake; no HTTP data is sent before approval.
    script=_CERTIFICATE.replace('param([string]$Address,[int]$Port)',
                                 "$Address='"+record['address']+"';$Port="+str(port))
    info=powershell(script)
    der=base64.b64decode(info['der'],validate=True)
    fingerprint=hashlib.sha256(der).hexdigest()
    hostname=info['hostname']
    if not isinstance(hostname,str) or not hostname or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-' for c in hostname):
        raise ValueError('Nom de certificat invalide.')
    endpoint='https://'+hostname+':'+str(port)+'/eSCL'
    token=uuid.uuid4().hex
    with _configuration_lock:
        expired=[key for key,value in _challenges.items() if value['expires']<time.monotonic()]
        for key in expired:del _challenges[key]
        if len(_challenges)>=32:raise ValueError('Trop de demandes de certificat en attente.')
        _challenges[token]=dict(record,endpoint=endpoint,der=der,sha256=fingerprint,expires=time.monotonic()+300)
    return dict(token=token,hostname=hostname,subject=info['subject'],sha256=fingerprint,
                valid_from=info['valid_from'],valid_until=info['valid_until'])


def approve_certificate(folder, token):
    with _configuration_lock:
        record=_challenges.pop(token,None)
        if not record or record['expires']<time.monotonic():raise ValueError('Approbation expirée ; recommencez.')
        folder=Path(folder);certificates=folder/'certificates';certificates.mkdir(parents=True,exist_ok=True)
        cert=certificates/(record['sha256']+'.der')
        staged=cert.with_suffix('.tmp');staged.write_bytes(record['der']);staged.replace(cert)
        # A trusted context still validates hostname and expiry at scan time.
        Scanner(record['endpoint'],record['address'],cert,record['sha256'])
        records = saved_records(folder)
        current = connection_id(record['endpoint'], record['address'])
        device = current
        for previous in records:
            try:
                if connection_id(previous['endpoint'], previous['address']) != current:
                    continue
                device = record_id(previous)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
            records.remove(previous)
            break
        replacement = {key: record[key] for key in ('name', 'endpoint', 'address', 'sha256', 'instance', 'container')}
        records.append(dict(replacement, id=device))
        save_records(folder, records)
        return {'approved':True,'device':device}


def acquire(action, folder, device, settings_folder):
    record = connections(settings_folder).get(device)
    if record is None:
        raise ValueError('Connexion API absente ou certificat non approuvé sur ce poste.')
    scanner = record['scanner']
    try:
        try:
            result = scanner.probe() if action == 'probe' else scanner.scan(folder)
        except OSError as error:
            if not (isinstance(error, PreflightUnavailable) or action == 'probe' and network_unavailable(error)):
                raise
            devices(settings_folder, device, refresh=True)
            replacement = connections(settings_folder).get(device)
            if (not replacement or replacement['sha256'] != record['sha256']
                    or (replacement['address'], replacement['endpoint']) == (record['address'], record['endpoint'])):
                raise
            scanner = replacement['scanner']
            result = scanner.probe() if action == 'probe' else scanner.scan(folder)
    except ssl.SSLError as error:
        raise ValueError('Le certificat du scanner ne peut pas être validé. Actualisez la liste puis vérifiez le certificat avant de l’approuver.') from error
    except OSError as error:
        if not network_unavailable(error):
            raise
        address = display_address(scanner.address, scanner.port)
        raise ValueError(f'Le scanner ne répond pas à {address}. Vérifiez qu’il est allumé et actualisez la liste des scanners.') from error
    if action == 'probe':
        available = result['state'] == 'Idle' and result['pdf']
        return {'available': available,
                'message': 'API eSCL accessible · PDF A4 couleur 200 dpi sur vitre.'
                           if available else 'Scanner occupé ou PDF non disponible.'}
    Path(result['output']).replace(Path(folder)/'page.pdf')
    return {'pdf': True}
