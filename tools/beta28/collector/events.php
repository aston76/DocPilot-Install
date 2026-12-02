<?php
declare(strict_types=1);

// Deploy under public_html/docpilot-support with private state outside the web root.
ini_set('display_errors', '0');
umask(0077);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: private, no-store, max-age=0');
header('X-Content-Type-Options: nosniff');
const TEST_REFERENCE = 'DP-000000000000';

function respond(int $status, array $data): void {
    http_response_code($status);
    echo json_encode($data, JSON_THROW_ON_ERROR);
    exit;
}

function report_valid($report): bool {
    if (!is_array($report) || ($report['schema'] ?? null) !== 1) return false;
    $patterns = [
        'reference' => '/^DP-[A-F0-9]{12}$/D',
        'version' => '/^v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(?:-beta\.[0-9]{1,4})?$/D',
        'event_id' => '/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/D',
        'occurred_at' => '/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/D',
    ];
    foreach ($patterns as $field => $pattern) {
        if (!is_string($report[$field] ?? null) || preg_match($pattern, $report[$field]) !== 1) return false;
    }
    $instant = DateTimeImmutable::createFromFormat('!Y-m-d\TH:i:s\Z', $report['occurred_at'], new DateTimeZone('UTC'));
    if (!$instant || $instant->format('Y-m-d\TH:i:s\Z') !== $report['occurred_at'] || substr($report['occurred_at'], 0, 4) === '0000') return false;
    $vocabulary = json_decode(file_get_contents(__DIR__.'/vocabulary.json'), true, 8, JSON_THROW_ON_ERROR);
    if (!array_key_exists('event', $report)) return false;
    $metrics = ['http_status' => [100,599], 'count' => [0,1000], 'line' => [1,10000000], 'column' => [1,10000000]];
    foreach ($report as $field => $value) {
        if ($field === 'schema' || isset($patterns[$field])) continue;
        if (isset($vocabulary[$field])) {
            if (!is_string($value) || !in_array($value, $vocabulary[$field], true)) return false;
        } elseif ($field === 'site') {
            if (!is_string($value) || !preg_match('/^[a-f0-9]{12}$/D', $value)) return false;
        } elseif (isset($metrics[$field])) {
            if (!is_int($value) || $value < $metrics[$field][0] || $value > $metrics[$field][1]) return false;
        } else {
            return false;
        }
    }
    return ($report['event'] === 'support.retest') === (($report['status'] ?? null) === 'resolved');
}

function database(string $private): PDO {
    $db = new PDO('sqlite:'.$private.'/events.sqlite3', null, null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
    $db->exec('PRAGMA busy_timeout=3000');
    $db->exec('CREATE TABLE IF NOT EXISTS reports (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, reference TEXT NOT NULL, received INTEGER NOT NULL, payload TEXT NOT NULL)');
    $db->exec('CREATE INDEX IF NOT EXISTS reports_time ON reports(received)');
    $db->exec('CREATE TABLE IF NOT EXISTS limits (bucket INTEGER NOT NULL, subject TEXT NOT NULL, amount INTEGER NOT NULL, PRIMARY KEY(bucket,subject))');
    return $db;
}

function execute_sql(PDO $db, string $sql, array $params): PDOStatement {
    $statement = $db->prepare($sql);
    $statement->execute($params);
    return $statement;
}

function list_reports(PDO $db): void {
    $after = $_GET['after'] ?? '0';
    $limit = $_GET['limit'] ?? '50';
    $test = $_GET['test'] ?? '0';
    if (array_diff(array_keys($_GET), ['after','limit','test']) ||
        !is_string($after) || !preg_match('/^[0-9]{1,15}$/D', $after) ||
        !is_string($limit) || !preg_match('/^[0-9]{1,3}$/D', $limit) ||
        (int)$limit < 1 || (int)$limit > 100 || !in_array($test, ['0','1'], true)) {
        respond(400, ['error'=>'invalid_parameters']);
    }
    $filter = $test === '1' ? '=' : '<>';
    $rows = execute_sql($db, 'SELECT seq,received,payload FROM reports WHERE seq > ? AND reference '.$filter.' ? AND received >= ? ORDER BY seq LIMIT '.((int)$limit+1), [(int)$after, TEST_REFERENCE, time()-30*86400])->fetchAll(PDO::FETCH_ASSOC);
    $more = count($rows) > (int)$limit;
    if ($more) array_pop($rows);
    // The periodic support reader also expires old rows when no new reports arrive.
    execute_sql($db, 'DELETE FROM reports WHERE received < ?', [time()-30*86400]);
    execute_sql($db, 'DELETE FROM limits WHERE bucket < ?', [intdiv(time(),3600)]);
    $events = [];
    $cursor = (int)$after;
    foreach ($rows as $row) {
        $cursor = (int)$row['seq'];
        $events[] = ['cursor'=>$cursor, 'received_at'=>gmdate('Y-m-d\TH:i:s\Z', (int)$row['received']), 'report'=>json_decode($row['payload'], true, 8, JSON_THROW_ON_ERROR)];
    }
    respond(200, ['events'=>$events, 'next_cursor'=>$cursor, 'has_more'=>$more]);
}

function accept_report(PDO $db, array $report, string $salt): void {
    ksort($report);
    $payload = json_encode($report, JSON_THROW_ON_ERROR);
    $now = time();
    $hour = intdiv($now,3600);
    $db->exec('BEGIN IMMEDIATE');
    execute_sql($db, 'DELETE FROM reports WHERE received < ?', [$now-30*86400]);
    execute_sql($db, 'DELETE FROM limits WHERE bucket < ?', [$hour]);
    $existing = execute_sql($db, 'SELECT payload FROM reports WHERE event_id = ?', [$report['event_id']])->fetchColumn();
    if ($existing !== false) {
        $db->exec('COMMIT');
        if ($existing !== $payload) respond(409, ['error'=>'event_id_conflict']);
        respond(200, ['reference'=>$report['reference'], 'event_id'=>$report['event_id']]);
    }
    $ipKey = hash_hmac('sha256', $hour.'|'.($_SERVER['REMOTE_ADDR'] ?? ''), $salt);
    $subjects = ['host'=>800, 'ip-'.$ipKey=>180, 'ref-'.$report['reference']=>90];
    foreach ($subjects as $subject => $quota) {
        $count = (int)execute_sql($db, 'SELECT amount FROM limits WHERE bucket=? AND subject=?', [$hour,$subject])->fetchColumn();
        if ($count >= $quota) {
            $db->exec('ROLLBACK');
            header('Retry-After: '.(3600-$now%3600));
            respond(429, ['error'=>'rate_limited']);
        }
    }
    if ((int)$db->query('SELECT COUNT(*) FROM reports')->fetchColumn() >= 30000) {
        $db->exec('ROLLBACK');
        header('Retry-After: 3600');
        respond(429, ['error'=>'capacity']);
    }
    execute_sql($db, 'INSERT INTO reports (event_id,reference,received,payload) VALUES (?,?,?,?)', [$report['event_id'],$report['reference'],$now,$payload]);
    foreach ($subjects as $subject => $_) {
        execute_sql($db, 'INSERT INTO limits(bucket,subject,amount) VALUES (?,?,1) ON CONFLICT(bucket,subject) DO UPDATE SET amount=amount+1', [$hour,$subject]);
    }
    $db->exec('COMMIT');
    respond(201, ['reference'=>$report['reference'], 'event_id'=>$report['event_id']]);
}

try {
    $method = $_SERVER['REQUEST_METHOD'] ?? '';
    if (!in_array($method, ['GET','POST'], true)) {
        header('Allow: GET, POST');
        respond(405, ['error'=>'method']);
    }
    $private = dirname(__DIR__, 2).'/private/docpilot-support';
    $settings = json_decode(file_get_contents($private.'/config.json'), true, 4, JSON_THROW_ON_ERROR);
    if ($method === 'GET') {
        $token = $_SERVER['HTTP_X_DOCPILOT_READ_TOKEN'] ?? '';
        if (!is_string($token) || strlen($token) !== 64 || !hash_equals($settings['read_hash'],hash('sha256',$token))) respond(401, ['error'=>'unauthorized']);
        list_reports(database($private));
    }
    if (!empty($_GET)) respond(400, ['error'=>'invalid_parameters']);
    if (strtolower(trim(explode(';', $_SERVER['CONTENT_TYPE'] ?? '')[0])) !== 'application/json') respond(415,['error'=>'content_type']);
    if ((int)($_SERVER['CONTENT_LENGTH'] ?? 0) > 2048) respond(413, ['error'=>'too_large']);
    $raw = file_get_contents('php://input', false, null, 0, 2049);
    if ($raw === false || strlen($raw) > 2048) respond(413, ['error'=>'too_large']);
    $report = json_decode($raw,true,8);
    if (!report_valid($report)) respond(422, ['error'=>'invalid_event']);
    accept_report(database($private),$report,$settings['rate_salt']);
} catch (Throwable $e) {
    // Exceptions can contain filesystem paths. Keep them out of the HTTP response.
    respond(503, ['error'=>'unavailable']);
}
