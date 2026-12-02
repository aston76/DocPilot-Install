<?php
declare(strict_types=1);

// Private attachments share the event database and expire with their parent report.
ini_set('display_errors', '0');
umask(0077);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: private, no-store');
header('X-Content-Type-Options: nosniff');

function reply(int $code, array $data): void {
    http_response_code($code);
    echo json_encode($data, JSON_THROW_ON_ERROR);
    exit;
}

function identifiers(array $data): bool {
    return is_string($data['reference'] ?? null) && preg_match('/^DP-[A-F0-9]{12}$/D', $data['reference']) &&
        is_string($data['event_id'] ?? null) && preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/D', $data['event_id']);
}

function stmt(PDO $db, string $sql, array $params): PDOStatement {
    $stmt = $db->prepare($sql);
    $stmt->execute($params);
    return $stmt;
}

function chunk_png(string $name, string $data): string {
    return pack('N',strlen($data)).$name.$data.hash('crc32b',$name.$data,true);
}

function clean_png($encoded): ?string {
    if (!is_string($encoded) || strlen($encoded)>87384) return null;
    $png = base64_decode($encoded,true);
    $magic = "\x89PNG\r\n\x1a\n";
    if ($png===false || strlen($png)>65536 || substr($png,0,8)!==$magic) return null;
    $offset=8; $header=null; $compressed=''; $size=0; $height=0;
    while ($offset+12 <= strlen($png)) {
        $length=unpack('N',substr($png,$offset,4))[1];
        if ($length>strlen($png)-$offset-12) return null;
        $type=substr($png,$offset+4,4); $body=substr($png,$offset+8,$length);
        if (substr($png,$offset+8+$length,4)!==hash('crc32b',$type.$body,true)) return null;
        $offset += 12+$length;
        if ($header===null) {
            if ($type!=='IHDR' || $length!==13) return null;
            $h=unpack('Nw/Nh/Cdepth/Ccolor/Cmethod/Cfilter/Cinterlace',$body);
            if ($h['w']!==800 || $h['h']!==500 || $h['depth']!==8 ||
                !in_array($h['color'],[2,6],true) || $h['method'] || $h['filter'] || $h['interlace']) return null;
            $header=$body; $height=$h['h']; $size=1+$h['w']*($h['color']===2?3:4);
        } elseif ($type==='IDAT') {
            $compressed.=$body;
        } elseif ($type==='IEND') {
            if ($length || $offset!==strlen($png) || $compressed==='') return null;
            $rows=@zlib_decode($compressed,$size*$height);
            if ($rows===false || strlen($rows)!==$size*$height) return null;
            for ($i=0;$i<$height;$i++) if (ord($rows[$i*$size])>4) return null;
            // Rebuild the image, discarding auxiliary chunks, text, profiles and trailing data.
            $clean=$magic.chunk_png('IHDR',$header).chunk_png('IDAT',gzcompress($rows,7)).chunk_png('IEND','');
            $image=@imagecreatefromstring($clean);
            if ($image===false || !imageistruecolor($image)) return null;
            $pins=[[0,0,0x29444F],[799,25,0x29444F],[0,26,0xF4F6F7],[0,480,0xB8C4CA],[799,499,0xE2ECEE]];
            foreach ($pins as [$x,$y,$rgb]) if (imagecolorat($image,$x,$y)!==$rgb) return null;
            $palette=array_fill_keys(array_map('hexdec',['F4F6F7','FFFFFF','D5DCE0','B8C4CA','687980','263540','29444F','457987','E2ECEE','75424B','F4E2E3','354F5C']),true);
            for ($y=0;$y<500;$y++) for ($x=0;$x<800;$x++) {
                if (!isset($palette[imagecolorat($image,$x,$y)])) return null;
            }
            return $clean;
        } elseif (!in_array($type,['sRGB','gAMA','cHRM','pHYs','sBIT'],true)) {
            return null;
        }
    }
    return null;
}

function screen_request(): void {
    $method=$_SERVER['REQUEST_METHOD'] ?? '';
    $dir=dirname(__DIR__,2).'/private/docpilot-support';
    if ($method==='GET') {
        $token=$_SERVER['HTTP_X_DOCPILOT_READ_TOKEN'] ?? '';
        $settings=json_decode(file_get_contents($dir.'/config.json'),true,4,JSON_THROW_ON_ERROR);
        if (strlen($token)!==64 || !hash_equals($settings['read_hash'],hash('sha256',$token))) reply(401,['error'=>'unauthorized']);
        $input=$_GET;
        if (count($input)!==2 || !identifiers($input)) reply(400,['error'=>'parameters']);
    } elseif ($method==='POST') {
        if ($_GET) reply(400,['error'=>'parameters']);
        if (strtolower(trim(explode(';',$_SERVER['CONTENT_TYPE'] ?? '')[0]))!=='application/json') reply(415,['error'=>'content_type']);
        if ((int)($_SERVER['CONTENT_LENGTH'] ?? 0)>265000) reply(413,['error'=>'too_large']);
        $raw=file_get_contents('php://input',false,null,0,265001);
        if ($raw===false || strlen($raw)>265000) reply(413,['error'=>'too_large']);
        $input=json_decode($raw,true,6);
        if (!is_array($input) || !identifiers($input) || count($input)!==3 ||
            !is_array($input['frames'] ?? null) || !array_is_list($input['frames']) ||
            count($input['frames'])<1 || count($input['frames'])>3) reply(422,['error'=>'invalid_frames']);
    } else {
        header('Allow: GET, POST'); reply(405,['error'=>'method']);
    }
    $db=new PDO('sqlite:'.$dir.'/events.sqlite3',null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);
    $db->exec('PRAGMA busy_timeout=3000');
    $db->exec('CREATE TABLE IF NOT EXISTS screenshots(event_id TEXT PRIMARY KEY, body TEXT NOT NULL, digest TEXT NOT NULL, bytes INTEGER NOT NULL)');
    $db->exec('CREATE TRIGGER IF NOT EXISTS expire_screens AFTER DELETE ON reports BEGIN DELETE FROM screenshots WHERE event_id=OLD.event_id; END');
    $pair=[$input['event_id'],$input['reference']];
    $owner=stmt($db,'SELECT received,payload FROM reports WHERE event_id=? AND reference=?',$pair)->fetch(PDO::FETCH_ASSOC);
    if (!$owner || (int)$owner['received']<time()-30*86400 || (json_decode($owner['payload'],true)['event'] ?? '')==='support.retest') reply(404,['error'=>'occurrence_unknown']);
    $ack=['reference'=>$pair[1],'event_id'=>$pair[0]];
    if ($method==='GET') {
        $json=stmt($db,'SELECT body FROM screenshots WHERE event_id=?',[$pair[0]])->fetchColumn();
        if ($json===false) reply(404,['error'=>'frames_pending']);
        reply(200,$ack+['frames'=>json_decode($json,true,4,JSON_THROW_ON_ERROR)]);
    }
    // Cheap known retries avoid image decoding. A second writer cannot overwrite an occurrence.
    $digest=hash('sha256',json_encode($input['frames'],JSON_THROW_ON_ERROR));
    $existing=stmt($db,'SELECT digest FROM screenshots WHERE event_id=?',[$pair[0]])->fetchColumn();
    if ($existing!==false) {
        if (!hash_equals($existing,$digest)) reply(409,['error'=>'occurrence_conflict']);
        reply(200,$ack+['stored'=>true]);
    }
    $frames=[];
    foreach ($input['frames'] as $frame) {
        if (!is_array($frame) || count($frame)!==2 || !is_int($frame['age_ms'] ?? null) ||
            $frame['age_ms']<0 || $frame['age_ms']>120000 || ($png=clean_png($frame['image'] ?? null))===null) reply(422,['error'=>'invalid_frame']);
        $frames[]=['age_ms'=>$frame['age_ms'],'image'=>base64_encode($png)];
    }
    $body=json_encode($frames,JSON_THROW_ON_ERROR);
    $db->exec('BEGIN IMMEDIATE');
    $existing=stmt($db,'SELECT digest FROM screenshots WHERE event_id=?',[$pair[0]])->fetchColumn();
    if ($existing!==false) {
        $db->exec('ROLLBACK');
        if (!hash_equals($existing,$digest)) reply(409,['error'=>'occurrence_conflict']);
        reply(200,$ack+['stored'=>true]);
    }
    if (!stmt($db,'SELECT 1 FROM reports WHERE event_id=? AND reference=?',$pair)->fetchColumn()) { $db->exec('ROLLBACK'); reply(404,['error'=>'occurrence_unknown']); }
    if ((int)$db->query('SELECT COALESCE(SUM(bytes),0) FROM screenshots')->fetchColumn()+strlen($body)>256*1024*1024) {
        $db->exec('ROLLBACK'); header('Retry-After: 3600'); reply(429,['error'=>'capacity']);
    }
    stmt($db,'INSERT INTO screenshots(event_id,body,digest,bytes) VALUES(?,?,?,?)',[$pair[0],$body,$digest,strlen($body)]);
    $db->exec('COMMIT');
    reply(201,$ack+['stored'=>true]);
}

if (!defined('DOCPILOT_SCREEN_LIBRARY')) {
    try { screen_request(); } catch (Throwable $e) { reply(503,['error'=>'unavailable']); }
}
