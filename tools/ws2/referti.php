<?php
// Read-only index of the diagnostic reports that probe.php stores in probe-data/<app>/.
// Lives on ws2 at mg4/referti.php, next to probe.php. Nothing here writes or deletes.
//
//   GET referti.php                         -> drawers (one per app) with their report count
//   GET referti.php?app=dashcam             -> newest reports first, with their "#" header lines
//       &limit=30 &since=20261201 &q=SAIC     (since: name prefix; q: substring in the header)
//   GET referti.php?app=dashcam&f=<name>    -> one report, as text/plain
//
// Every request carries the key in the X-Referti-Key header. Only its SHA-256 is written here,
// so this file can sit in a public repository; the key itself stays in tools/referti.key on the
// computer that reads the reports, which git ignores.

const KEY_SHA256 = 'f840dbcc404c58d4f89e51d121726b9f097ac049955f53f4a80912e9e5be0e2f';
const DATA_DIR = __DIR__ . '/probe-data';
const NAME_RE = '/^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\.txt$/';
const APP_RE = '/^[a-z0-9_-]{1,40}$/';
const HEADER_LINES = 12;

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');

function fail($code, $message) {
    http_response_code($code);
    header('Content-Type: text/plain; charset=utf-8');
    echo $message, "\n";
    exit;
}

function answer($data) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), "\n";
    exit;
}

// The "#" lines probe.php writes at the top: when it arrived (UTC) and the note the app sent.
function header_of($path) {
    $lines = array();
    $h = @fopen($path, 'r');
    if ($h === false) return $lines;
    while (count($lines) < HEADER_LINES && ($line = fgets($h)) !== false) {
        $line = rtrim($line, "\r\n");
        if ($line === '') continue;
        if ($line[0] !== '#') break;
        $lines[] = ltrim(substr($line, 1));
    }
    fclose($h);
    return $lines;
}

$given = isset($_SERVER['HTTP_X_REFERTI_KEY']) ? $_SERVER['HTTP_X_REFERTI_KEY'] : '';
if ($given === '' || !hash_equals(KEY_SHA256, hash('sha256', $given))) {
    fail(403, 'forbidden');
}

if (!isset($_GET['app'])) {
    $apps = array();
    foreach (scandir(DATA_DIR) ?: array() as $entry) {
        if (preg_match(APP_RE, $entry) && is_dir(DATA_DIR . '/' . $entry)) {
            $apps[$entry] = count(preg_grep(NAME_RE, scandir(DATA_DIR . '/' . $entry) ?: array()));
        }
    }
    answer(array('apps' => $apps));
}

$app = $_GET['app'];
if (!preg_match(APP_RE, $app) || !is_dir(DATA_DIR . '/' . $app)) fail(404, 'no such app');
$dir = DATA_DIR . '/' . $app;

if (isset($_GET['f'])) {
    $name = $_GET['f'];
    if (!preg_match(NAME_RE, $name) || !is_file($dir . '/' . $name)) fail(404, 'no such report');
    header('Content-Type: text/plain; charset=utf-8');
    header('Content-Length: ' . filesize($dir . '/' . $name));
    readfile($dir . '/' . $name);
    exit;
}

$limit = isset($_GET['limit']) ? max(1, min(1000, (int) $_GET['limit'])) : 30;
$since = isset($_GET['since']) ? preg_replace('/[^0-9-]/', '', $_GET['since']) : '';
$q = isset($_GET['q']) ? (string) $_GET['q'] : '';

$names = array_values(preg_grep(NAME_RE, scandir($dir) ?: array()));
rsort($names, SORT_STRING); // the name starts with the UTC time, so this is newest first
$total = count($names);

$out = array();
foreach ($names as $name) {
    if ($since !== '' && strcmp($name, $since) < 0) break;
    $head = header_of($dir . '/' . $name);
    if ($q !== '' && stripos(implode("\n", $head), $q) === false) continue;
    $out[] = array('name' => $name, 'size' => filesize($dir . '/' . $name), 'header' => $head);
    if (count($out) >= $limit) break;
}

answer(array('app' => $app, 'total' => $total, 'shown' => count($out), 'reports' => $out));
