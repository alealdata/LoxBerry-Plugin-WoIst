<?php
require_once "loxberry_web.php";
require_once "common.php";
ini_set('display_errors', '0');
$tabs = array('map' => 'Karte', 'devices' => 'Geräte', 'presence' => 'Anwesenheit', 'zones' => 'Zonen', 'loxone' => 'Loxone', 'settings' => 'Einstellungen');
$tab = isset($_GET['tab']) && is_string($_GET['tab']) ? $_GET['tab'] : '';
if ($tab === 'overview') $tab = 'devices';
if (!isset($tabs[$tab]) && $tab !== 'help') $tab = 'map';      // the help has no tab, it opens with the question mark of LoxBerry
$navbar = array();
$i = 1;
foreach ($tabs as $k => $label) {
    $navbar[$i] = array('Name' => $label, 'URL' => 'index.php?tab=' . $k);
    if ($k == $tab) $navbar[$i]['active'] = true;
    $i++;
}
LBWeb::lbheader("Wo ist?", "index.php?tab=help", "help.html");
$ms = array();
foreach (LBSystem::get_miniservers() as $n => $m) $ms[(string)$n] = $m['Name'];
$js = JSON_HEX_TAG | JSON_HEX_AMP;
?>
<link rel="stylesheet" href="ui.css?v=<?= h(@filemtime(__DIR__ . '/ui.css')) ?>">
<div id="wo-app" class="ds-page"><div id="wo-root"><?php if ($tab === 'help') { ?><h1 class="wo-lead">Hilfe</h1><?php readfile(LBPTEMPLATEDIR . '/de/help.html'); } else echo 'Lade …'; ?></div></div>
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
