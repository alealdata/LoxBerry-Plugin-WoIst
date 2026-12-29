<?php
// Shared helpers of the web pages
require_once "loxberry_system.php";
define('WO_SH', LBPBINDIR . '/woist.sh');
define('WO_PY', LBPBINDIR . '/woist.py');

function h($s) { return htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8'); }

function wo_updating() {
    $dir = LBPDATADIR . '.upgrade';
    clearstatcache();
    return file_exists($dir) && time() - (int)@filemtime($dir) < 1800;
}

/* one request to the service. The socket is only accessible for the user loxberry */
function wo_ask($q, $timeout = 120) {
    $path = (is_dir('/dev/shm') ? '/dev/shm/' . basename(LBPBINDIR) : LBPLOGDIR) . '/woist.sock';
    $s = @stream_socket_client('unix://' . $path, $no, $err, 5);
    if (!$s) return array('ok' => false, 'down' => true, 'error' => 'Der Dienst läuft nicht');
    stream_set_timeout($s, $timeout);
    $line = json_encode($q, JSON_UNESCAPED_UNICODE) . "\n";
    for ($n = 0; $n < strlen($line); $n += $w) { $w = @fwrite($s, substr($line, $n)); if (!$w) break; }
    $a = json_decode((string)stream_get_contents($s), true);
    fclose($s);
    return is_array($a) ? $a : array('ok' => false, 'error' => 'Der Dienst antwortet nicht. Dauert die Anfrage länger, lade die Seite in einer Minute neu');
}

function wo_service($what) {
    return trim((string)shell_exec('LBHOMEDIR=' . escapeshellarg(LBHOMEDIR) . ' bash ' . escapeshellarg(WO_SH) . ' ' . escapeshellarg($what) . ' 2>&1'));
}
