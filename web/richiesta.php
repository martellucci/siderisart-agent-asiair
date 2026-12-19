<?php
/**
 * SFRO — richieste dalle pagine web (2026-12-09)
 * /var/www/html/sfro/richiesta.php   (sorgente: /opt/sfro-agent/web/richiesta.php)
 *
 * Pulsanti "Aggiorna piani" (statistiche) e "Leggi ora da ASIAIR" (Deep Sky
 * Planner). Qui NON si esegue nulla e non c'e' alcuna credenziale: si crea un
 * file vuoto nella cartella spool, e il lavoro lo fa sfro_richieste.py (root),
 * avviato da sfro-richieste.path. L'esito si legge dal file di stato.
 *
 *   POST richiesta.php?cosa=piani|asiair_plan
 *        -> {"ok":true,"ts":<ora server>,"gia_in_coda":false}
 *   POST richiesta.php?cosa=completo&id=<10 esadecimali>&v=chiuso|aperto
 *        "Segna completato" / "Riapri" (statistiche, 2026-12-19). Anche qui
 *        solo un file vuoto: soggetto e scelta stanno nel NOME
 *        (completo-<id>-<v>); la richiesta opposta ancora in coda si toglie.
 *        asiair_plan solo con ASIAIR online, altrimenti 409
 *        {"ok":false,"offline":true,"err":"..."} (regola sotto, la stessa della vista)
 *   GET  richiesta.php
 *        -> {"ok":true,"ora":<ts>,"stato":{...},"in_coda":{"piani":false,...}}
 */

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

define('SPOOL', '/var/lib/sfro-agent/richieste');
define('STATO', '/var/lib/sfro-agent/richieste.json');
define('PLAN_FILE', '/var/lib/sfro-agent/asiair_plan.json');   // scritto da sfro-mqtt
$AMMESSE = ['piani', 'asiair_plan', 'completo'];
$CODA    = ['piani', 'asiair_plan'];      // quelle con un file a nome fisso

function rispondi($d, $code = 200) {
    http_response_code($code);
    echo json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

/* ASIAIR online: non spento con lo Shutdown da Telegram, ed eventi push freschi
   (sfro-mqtt li riceve solo a box acceso) oppure ultima lettura riuscita da meno
   di 12 minuti. E' la stessa regola dello stato nella vista ASIAIR dell'app. */
function asiair_online() {
    $raw = @file_get_contents(PLAN_FILE);
    $d = $raw !== false ? json_decode($raw, true) : null;
    if (!is_array($d) || ($d['final'] ?? null) === 'shutdown') return false;
    if (!empty($d['events_fresh'])) return true;
    $t = isset($d['read_at']) ? strtotime((string)$d['read_at']) : false;
    return $t !== false && time() - $t < 12 * 60;
}

clearstatcache();

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $cosa = isset($_GET['cosa']) ? (string)$_GET['cosa'] : '';
    if (!in_array($cosa, $AMMESSE, true)) {
        rispondi(['ok' => false, 'err' => 'richiesta sconosciuta'], 400);
    }
    if ($cosa === 'asiair_plan' && !asiair_online()) {
        rispondi(['ok' => false, 'offline' => true,
                  'err' => 'ASIAIR non online: lettura non richiesta'], 409);
    }
    $nome = $cosa;
    if ($cosa === 'completo') {
        $id = isset($_GET['id']) ? (string)$_GET['id'] : '';
        $v  = isset($_GET['v']) ? (string)$_GET['v'] : '';
        if (!preg_match('/^[0-9a-f]{10}$/', $id) || !in_array($v, ['chiuso', 'aperto'], true)) {
            rispondi(['ok' => false, 'err' => 'soggetto o scelta non validi'], 400);
        }
        @unlink(SPOOL . "/completo-$id-" . ($v === 'chiuso' ? 'aperto' : 'chiuso'));
        $nome = "completo-$id-$v";
    }
    $f = SPOOL . '/' . $nome;
    if (file_exists($f)) {
        rispondi(['ok' => true, 'ts' => time(), 'gia_in_coda' => true]);
    }
    $h = @fopen($f, 'x');               // creazione esclusiva, file vuoto
    if ($h === false) {
        if (file_exists($f)) {
            rispondi(['ok' => true, 'ts' => time(), 'gia_in_coda' => true]);
        }
        rispondi(['ok' => false, 'err' => 'cartella delle richieste non scrivibile'], 500);
    }
    fclose($h);
    rispondi(['ok' => true, 'ts' => time(), 'gia_in_coda' => false]);
}

if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
    rispondi(['ok' => false, 'err' => 'metodo non ammesso'], 405);
}

$raw   = @file_get_contents(STATO);
$stato = $raw !== false ? json_decode($raw, true) : null;
$coda  = [];
foreach ($CODA as $k) {
    $coda[$k] = file_exists(SPOOL . '/' . $k);
}
rispondi(['ok' => true, 'ora' => time(),
          'stato' => is_array($stato) ? $stato : new stdClass(),
          'in_coda' => $coda]);
