<?php
// JSON endpoint of the web pages. Almost everything is answered by the service; it also checks the input
require_once "common.php";
ini_set('display_errors', '0');
set_time_limit(180);
header('Cache-Control: no-store');

function out($d) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}
function fail($text) { out(array('ok' => false, 'error' => $text)); }

if ($_SERVER['REQUEST_METHOD'] === 'GET' && isset($_GET['action']) && $_GET['action'] === 'template') {
    $kind = isset($_GET['kind']) && in_array($_GET['kind'], array('udp', 'mqtt', 'out'), true) ? $_GET['kind'] : 'udp';
    $a = wo_ask(array('action' => 'template', 'kind' => $kind, 'base' => 'http://' . LBSystem::get_localip()), 20);
    if (empty($a['ok'])) fail($a['error']);
    $names = array('udp' => 'VIU_WoIst.xml', 'mqtt' => 'VIU_WoIst_MQTT.xml', 'out' => 'VO_WoIst.xml');
    header('Content-Type: application/xml; charset=utf-8');
    header('Content-Disposition: attachment; filename="' . $names[$kind] . '"');
    echo $a['xml'];
    exit;
}

// only POST with JSON: another web page cannot send that without asking (CSRF)
if ($_SERVER['REQUEST_METHOD'] !== 'POST' || stripos(isset($_SERVER['CONTENT_TYPE']) ? $_SERVER['CONTENT_TYPE'] : '', 'application/json') !== 0) fail('Nur per POST');
$q = json_decode((string)file_get_contents('php://input'), true);
if (!is_array($q) || !isset($q['action']) || !is_string($q['action'])) fail('Keine Daten');
if (wo_updating()) out(array('ok' => false, 'updating' => true, 'error' => 'Das Plugin wird gerade aktualisiert. Bitte warte, bis das Update fertig ist'));
$flag = LBPLOGDIR . '/setup.running';
$setup = file_exists($flag) && time() - filemtime($flag) < 1800;

// passwords and tag keys only over an encrypted connection
if (in_array($q['action'], array('login', 'tag_login', 'tag_import'), true) && !wo_secure()) fail('Nur über https. Öffne diese Seite mit https://');

switch ($q['action']) {
case 'get':
    $a = wo_ask($q, 20);
    $a['installed'] = is_executable(LBPDATADIR . '/venv/bin/python');
    $a['setup_running'] = $setup;
    $a['stopped'] = file_exists(LBPLOGDIR . '/stopped_by_user');
    out($a);

case 'service':
    $what = isset($q['what']) ? $q['what'] : '';
    if (!in_array($what, array('restart', 'stop'), true)) fail('Unbekannt');
    if ($what === 'stop') @touch(LBPLOGDIR . '/stopped_by_user'); else @unlink(LBPLOGDIR . '/stopped_by_user');
    $r = wo_service($what === 'stop' ? 'pause' : $what);
    out(array('ok' => in_array(strtok($r, "\n"), array('stopped', 'started', 'running'), true) && strpos($r, 'failed') === false && strpos($r, 'setup') === false, 'error' => 'Der Dienst startet nicht. Sieh ins Protokoll oder starte die Einrichtung neu'));

case 'setup':
    if ($setup) fail('Die Einrichtung läuft schon');
    @touch($flag);
    $env = 'LBHOMEDIR=' . escapeshellarg(LBHOMEDIR) . ' ';
    shell_exec('(' . $env . 'PYTHONUTF8=1 timeout 1700 python3 ' . escapeshellarg(WO_PY) . ' setup > ' . escapeshellarg(LBPLOGDIR . '/setup.log') . ' 2>&1; rm -f ' . escapeshellarg($flag) . '; '
        . $env . 'bash ' . escapeshellarg(WO_SH) . ' restart) > /dev/null 2>&1 &');
    out(array('ok' => true));

case 'log':
    $name = isset($q['name']) && $q['name'] === 'setup' ? '/setup.log' : '/woist.log';
    $lines = explode("\n", rtrim((string)@file_get_contents(LBPLOGDIR . $name)));
    out(array('ok' => true, 'log' => implode("\n", array_slice($lines, -300))));

case 'wifi_find':
    $q['from'] = $_SERVER['REMOTE_ADDR'];                      // the phone that shows this page can be chosen at once
    out(wo_ask($q));

case 'trigger':
    fail('Unbekannte Aktion');

default:
    out(wo_ask($q));
}
