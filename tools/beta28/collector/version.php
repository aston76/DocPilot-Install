<?php
declare(strict_types=1);

// Public, read-only version of the newest complete Windows release.
const RELEASE_ROOT = 'https://github.com/aston76/DocPilot-Install';
const RELEASE_API = 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20';
const ZIP_NAME = 'DocPilot-Windows-portable.zip';
const CACHE_SECONDS = 12;

function valid_tag($tag): bool {
    return is_string($tag) && preg_match('/^v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(?:-beta\.[0-9]{1,4})?$/D', $tag) === 1;
}

function highest(array $tags): array {
    $tags = array_values(array_unique(array_filter($tags, 'valid_tag')));
    usort($tags, static function ($a,$b) { return version_compare(substr($b,1),substr($a,1)); });
    return $tags;
}

function fetch_public(string $url, string $etag = ''): array {
    $agent = curl_init($url);
    $reply = '';
    $newEtag = '';
    $headers = ['Cache-Control: no-cache'];
    if ($etag !== '') $headers[] = 'If-None-Match: '.$etag;
    curl_setopt_array($agent, [
        CURLOPT_FOLLOWLOCATION=>false, CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS,
        CURLOPT_CONNECTTIMEOUT=>2, CURLOPT_TIMEOUT=>4,
        CURLOPT_USERAGENT=>'DocPilot-release-check/1', CURLOPT_HTTPHEADER=>$headers,
        CURLOPT_WRITEFUNCTION=>static function ($handle, $chunk) use (&$reply) {
            if (strlen($reply)+strlen($chunk) > 1048576) return 0;
            $reply .= $chunk;
            return strlen($chunk);
        },
        CURLOPT_HEADERFUNCTION=>static function ($handle, $header) use (&$newEtag) {
            if (stripos($header, 'etag:') === 0) {
                $candidate = trim(substr($header,5));
                if (preg_match('/^(?:W\/)?"[A-Za-z0-9_.:-]{1,160}"$/D',$candidate)) $newEtag = $candidate;
            }
            return strlen($header);
        }
    ]);
    $ok = curl_exec($agent);
    $http = (int)curl_getinfo($agent, CURLINFO_RESPONSE_CODE);
    if ($ok === false || !in_array($http,[200,304],true)) throw new RuntimeException('GitHub unavailable');
    return [$http,$reply,$newEtag];
}

function asset_names_ready(array $names): bool {
    return in_array(ZIP_NAME,$names,true) && in_array(ZIP_NAME.'.sha256',$names,true);
}

function api_version(callable $fetch): string {
    [, $body] = $fetch(RELEASE_API);
    $releases = json_decode($body,true,32,JSON_THROW_ON_ERROR);
    $tags = [];
    foreach ($releases as $release) {
        if (($release['draft'] ?? true) !== false || !valid_tag($release['tag_name'] ?? null)) continue;
        $assets = array_filter($release['assets'] ?? [], static function ($asset) {
            return ($asset['state'] ?? '') === 'uploaded' && ($asset['size'] ?? 0) > 0;
        });
        if (asset_names_ready(array_column($assets,'name'))) $tags[] = $release['tag_name'];
    }
    $best = highest($tags);
    if (!$best) throw new RuntimeException('No complete version');
    return $best[0];
}

function github_version(array $old, ?callable $fetch = null): array {
    $fetch = $fetch ?? 'fetch_public';
    // Most client polls go to GitHub's official conditional Atom feed without consuming REST quota.
    try {
        [$status,$xml,$etag] = $fetch(RELEASE_ROOT.'/releases.atom', $old['etag'] ?? '');
        $known = $old['version'] ?? '';
        if ($status === 304 && valid_tag($known)) return [$known,$old['etag']];
        $feed = simplexml_load_string($xml, 'SimpleXMLElement', LIBXML_NONET|LIBXML_NOERROR|LIBXML_NOWARNING);
        if (!$feed) throw new RuntimeException('Invalid release feed');
        $feed->registerXPathNamespace('a','http://www.w3.org/2005/Atom');
        $tags = [];
        $prefix = RELEASE_ROOT.'/releases/tag/';
        foreach ($feed->xpath('//a:entry/a:link[@rel="alternate"]') as $link) {
            $href = (string)$link['href'];
            if (strpos($href,$prefix) === 0) $tags[] = substr($href,strlen($prefix));
        }
        $tags = highest($tags);
        if (!$tags) throw new RuntimeException('No published tag');
        $tag = $tags[0];
        // An unchanged known version with a changed feed still needs its assets checked.
        [, $html] = $fetch(RELEASE_ROOT.'/releases/expanded_assets/'.$tag);
        $prefix = '/aston76/DocPilot-Install/releases/download/'.$tag.'/';
        foreach ([ZIP_NAME, ZIP_NAME.'.sha256'] as $name) {
            if (strpos($html,'href="'.$prefix.$name.'"') === false) throw new RuntimeException('Incomplete release');
        }
        return [$tag,$etag];
    } catch (Throwable $error) {
        // An incomplete new release or an unavailable Atom feed falls back to installed-channel rules.
        return [api_version($fetch),''];
    }
}

function release_response(): array {
    umask(0077);
    $directory = dirname(__DIR__,2).'/private/docpilot-support';
    $lock = fopen($directory.'/version.lock','c');
    if (!$lock || !flock($lock,LOCK_EX)) throw new RuntimeException('Cache busy');
    try {
        $file = $directory.'/version.json';
        $old = is_file($file) ? json_decode(file_get_contents($file),true) : [];
        if (!is_array($old)) $old = [];
        $now = time();
        if (($old['checked_at'] ?? 0) + CACHE_SECONDS > $now) return $old;
        try {
            [$tag,$etag] = github_version($old);
            $data = ['version'=>$tag,'etag'=>$etag,'checked_at'=>$now,'stale'=>false];
        } catch (Throwable $error) {
            $data = ['version'=>$old['version'] ?? '', 'etag'=>$old['etag'] ?? '', 'checked_at'=>$now,'stale'=>true];
        }
        $tmp = tempnam($directory,'version.');
        if ($tmp === false) throw new RuntimeException('Cannot allocate cache');
        try {
            $bytes = json_encode($data,JSON_THROW_ON_ERROR);
            if (file_put_contents($tmp,$bytes) !== strlen($bytes) || !rename($tmp,$file)) throw new RuntimeException('Cannot store cache');
        } finally {
            if (is_file($tmp)) unlink($tmp);
        }
        return $data;
    } finally {
        flock($lock,LOCK_UN);
        fclose($lock);
    }
}

if (PHP_SAPI !== 'cli' || realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__) {
    ini_set('display_errors','0');
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    $method = $_SERVER['REQUEST_METHOD'] ?? '';
    if (!in_array($method,['GET','HEAD'],true)) {
        http_response_code(405);
        header('Allow: GET, HEAD');
        echo '{"error":"method"}';
        exit;
    }
    try {
        $result = release_response();
        if (!valid_tag($result['version'] ?? null)) throw new RuntimeException('No prior version');
        echo json_encode(['version'=>$result['version'],'stale'=>$result['stale']],JSON_THROW_ON_ERROR);
    } catch (Throwable $error) {
        http_response_code(503);
        header('Retry-After: 12');
        echo '{"error":"unavailable"}';
    }
}
