<?php
require_once "loxberry_web.php";
require_once "common.php";
ini_set('display_errors', '0');
$tabs = array('overview' => 'Übersicht', 'map' => 'Karte', 'presence' => 'Anwesenheit', 'devices' => 'Geräte', 'zones' => 'Zonen', 'loxone' => 'Loxone', 'settings' => 'Einstellungen', 'help' => 'Hilfe');
$tab = isset($_GET['tab']) && is_string($_GET['tab']) && isset($tabs[$_GET['tab']]) ? $_GET['tab'] : 'overview';
$navbar = array();
$i = 1;
foreach ($tabs as $k => $label) {
    $navbar[$i] = array('Name' => $label, 'URL' => 'index.php?tab=' . $k);
    if ($k == $tab) $navbar[$i]['active'] = true;
    $i++;
}
LBWeb::lbheader("Wo ist?", "", "help.html");
$ms = array();
foreach (LBSystem::get_miniservers() as $n => $m) $ms[(string)$n] = $m['Name'];
$js = JSON_HEX_TAG | JSON_HEX_AMP;
?>
<link rel="stylesheet" href="ui.css?v=<?= h(@filemtime(__DIR__ . '/ui.css')) ?>">
<div id="wo-app" class="ds-page"><div id="wo-root">Lade …</div></div>
<div id="wo-toast" role="status"></div>
<script>
const TAB = <?= json_encode($tab, $js) ?>;
const MINISERVERS = <?= json_encode((object)$ms, $js) ?>;
</script>
<?php if ($tab === 'map') { ?>
<link rel="stylesheet" href="leaflet.css">
<script src="leaflet.js"></script>
<?php } ?>
<script src="ui.js?v=<?= h(@filemtime(__DIR__ . '/ui.js')) ?>"></script>
<?php
LBWeb::lbfooter();
