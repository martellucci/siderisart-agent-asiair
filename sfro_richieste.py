#!/usr/bin/env python3
"""
SFRO — richieste dalle pagine web (2026-12-09).

Due pulsanti, nessuna credenziale sul web:
  - "Aggiorna piani"          (pagina statistiche)          -> richiesta `piani`
  - "Leggi ora da ASIAIR"     (vista ASIAIR di Deep Sky Planner) -> richiesta `asiair_plan`

richiesta.php (Apache, www-data) NON esegue nulla: crea un file vuoto col nome
della richiesta nella cartella spool. Questo script, avviato da
sfro-richieste.path come root, e' l'unico che usa il service account Drive e la
chiave ASIAIR, che restano a root come prima. Il contenuto dei file non viene
mai letto: conta solo il nome, e solo se e' nell'elenco RICHIESTE. Ogni altra
voce nello spool viene cancellata e basta.

  piani        -> sfro_piani.sync (rilettura da Drive) + pagina statistiche
                  rigenerata: le stesse due chiamate di fine notte.
  asiair_plan  -> lettura del piano attivo in SOLA LETTURA (get_app_state,
                  get_enabled_plan, get_wheel_setting: le stesse del poll di
                  sfro-mqtt e dell'ultima lettura allo Shutdown). Riuscita:
                  riscrive il file della vista ASIAIR, che sfro-mqtt adotta
                  perche' piu' nuovo. Fallita (ASIAIR spento): il file resta
                  com'e', con l'ultima lettura buona.

  completo-<id>-<chiuso|aperto>
               -> "Segna completato" / "Riapri" della pagina statistiche
                  (2026-12-19): l'id (10 esadecimali, sfro_report.sogg_id) si
                  risolve fra i soggetti a diario, la scelta va in
                  report.completati_file e la pagina si rigenera. Anche qui
                  conta solo il nome; se in coda ci sono entrambe le scelte per
                  lo stesso soggetto vince il file piu' recente.

Esito nel file di stato (JSON 0644, lo legge richiesta.php):
  {"piani": {"stato": "in_corso"|"fatto", "ok": bool, "msg": "...",
             "inizio_ts": 0.0, "fine_ts": 0.0}, "asiair_plan": {...}}
Lo stato "in_corso" si scrive PRIMA di cancellare il file di richiesta: chi
aspetta l'esito non vede mai un momento con la coda vuota e l'esito vecchio.

Uso:  python3 sfro_richieste.py --config config.yaml
      python3 sfro_richieste.py --config config.yaml --esegui piani
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("sfro-richieste")

DEFAULTS = {
    "spool_dir": "/var/lib/sfro-agent/richieste",      # root:www-data 0730
    "stato_file": "/var/lib/sfro-agent/richieste.json",
    "lock_file": "/var/lib/sfro-agent/richieste.lock",
    # secondi minimi fra due esecuzioni della stessa richiesta: un doppio clic
    # o una pagina aperta su due dispositivi non rifanno il lavoro
    "intervallo_min": {"piani": 30, "asiair_plan": 20},
}

# ordine di esecuzione: prima la lettura ASIAIR, che dura pochi secondi
RICHIESTE = ("asiair_plan", "piani")
RE_COMPLETO = re.compile(r"^completo-([0-9a-f]{10})-(chiuso|aperto)$")


def rq_cfg(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    out.update(cfg.get("richieste", {}) or {})
    return out


# --------------------------------------------------------------------------- #
# stato
# --------------------------------------------------------------------------- #
def leggi_stato(path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def scrivi_stato(path, d: dict):
    """Atomico, 0644: lo legge Apache."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- #
# lavori
# --------------------------------------------------------------------------- #
def aggiorna_piani(cfg: dict) -> tuple[bool, str]:
    try:
        import sfro_piani as PI
    except ImportError:                     # il modulo dei piani e' facoltativo
        return False, "Piani di acquisizione non installati (manca sfro_piani.py)."
    import sfro_sessionlog as SL
    try:
        r = PI.sync(cfg)
    except Exception as e:
        log.warning("piani: %s", e)
        return False, f"Drive non raggiungibile ({e}): restano i piani letti l'ultima volta."
    if r.get("skipped"):
        return False, "Piani di acquisizione disattivati in configurazione."
    camb = r.get("cambiati") or []
    msg = f"{r.get('piani', 0)} piani su Drive"
    if camb:
        nomi = [Path(n).stem.replace("_piano_acquisizione", "").replace(" piano acquisizione", "")
                for n in camb]
        msg += f", {len(camb)} nuovi o modificati: " + ", ".join(nomi[:6]) + ("…" if len(nomi) > 6 else "")
    else:
        msg += ", nessuno nuovo o modificato"
    rep = SL.build_report(cfg)
    if rep.get("error") or rep.get("skipped"):
        return False, msg + f". Pagina NON rigenerata ({rep.get('error') or 'report disattivato'})."
    return True, msg + "."


def leggi_asiair(cfg: dict) -> tuple[bool, str]:
    import sfro_mqtt as MQ
    from sfro_agent import AsiairControl
    path = (cfg.get("mqtt", {}) or {}).get("plan_dump_path", MQ.PLAN_DUMP_DEFAULT)
    if not path:
        return False, "Copia del piano per la vista ASIAIR disattivata in configurazione."
    ac = AsiairControl(cfg.get("asiair", {}) or {})
    if not ac.available:
        return False, "ASIAIR non configurato."
    tz = ZoneInfo(cfg.get("timezone_observatory", "UTC"))
    try:
        with ac._client() as c:
            snap = MQ.plan_snapshot(c, tz)
    except Exception as e:
        log.info("asiair_plan: %s", e)
        perche = getattr(e, "strerror", None) or str(e) or type(e).__name__
        if isinstance(e, (TimeoutError, ConnectionError)) or getattr(e, "errno", None) in (110, 111, 112, 113):
            return False, f"ASIAIR non raggiungibile, probabilmente spento ({perche}): resta l'ultima lettura."
        return False, f"ASIAIR non letto ({perche}): resta l'ultima lettura."
    MQ.write_plan_dump(path, MQ.build_plan_dump(snap, tz), tz)
    p = snap.get("plan") or {}
    if not p:
        return True, "ASIAIR letto: nessun piano attivo."
    n = len(p.get("targets") or [])
    return True, f"Piano «{p.get('plan_name') or 'senza nome'}» letto ora dall'ASIAIR ({n} target)."


def segna_completati(cfg: dict, voci: list) -> tuple[bool, str]:
    """voci = [(id, 'chiuso'|'aperto'), ...] -> file dei completati + pagina."""
    import sfro_report as RP
    import sfro_sessionlog as SL
    noti = {RP.sogg_id(k): k for k in RP.soggetti_noti(cfg)}
    comp = RP.leggi_completati(cfg)
    fatti, ignoti = [], 0
    for id_, v in voci:
        k = noti.get(id_)
        if not k:
            ignoti += 1
            continue
        comp[k] = {"v": v, "ts": datetime.now().isoformat(timespec="seconds")}
        fatti.append(f"{k} {'segnato come completato' if v == 'chiuso' else 'riaperto'}")
    if not fatti:
        return False, "Soggetto non trovato a diario: nessuna modifica."
    RP.scrivi_completati(cfg, comp)
    msg = "; ".join(fatti) + "."
    if ignoti:
        msg += f" ({ignoti} richiesta/e per soggetti non trovati ignorate.)"
    rep = SL.build_report(cfg)
    if rep.get("error") or rep.get("skipped"):
        return False, msg + f" Pagina NON rigenerata ({rep.get('error') or 'report disattivato'})."
    return True, msg


LAVORI = {"piani": aggiorna_piani, "asiair_plan": leggi_asiair}


# --------------------------------------------------------------------------- #
# spool
# --------------------------------------------------------------------------- #
def _svuota(spool: Path) -> set:
    """Nomi presenti nello spool. Non apre mai i file: li cancella soltanto
    (unlink non segue i link simbolici)."""
    nomi = set()
    try:
        voci = list(os.scandir(spool))
    except FileNotFoundError:
        return nomi
    for e in voci:
        nomi.add(e.name)
        try:
            if e.is_dir(follow_symlinks=False):
                os.rmdir(e.path)
            else:
                os.unlink(e.path)
        except OSError as err:
            log.warning("spool: %s non rimosso (%s)", e.name, err)
    return nomi


def processa(cfg: dict, forza: list | None = None) -> dict:
    """Un giro: legge lo spool, esegue le richieste ammesse, scrive l'esito.
    forza = richieste da eseguire comunque (riga di comando)."""
    c = rq_cfg(cfg)
    spool = Path(c["spool_dir"])
    stato_f = c["stato_file"]
    Path(c["lock_file"]).parent.mkdir(parents=True, exist_ok=True)
    with open(c["lock_file"], "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            presenti = {e.name for e in os.scandir(spool)} if spool.is_dir() else set()
        except OSError:
            presenti = set()
        da_fare = [r for r in RICHIESTE if r in presenti or r in (forza or [])]
        # completo-<id>-<v>: per soggetto vince il file piu' recente (mtime:
        # il contenuto non si apre mai)
        scelte = {}
        for n in presenti:
            mt = RE_COMPLETO.match(n)
            if not mt:
                continue
            try:
                t = os.stat(spool / n, follow_symlinks=False).st_mtime
            except OSError:
                continue
            if mt.group(1) not in scelte or t >= scelte[mt.group(1)][1]:
                scelte[mt.group(1)] = (mt.group(2), t)
        voci = sorted((i, v) for i, (v, _) in scelte.items())
        if voci:
            da_fare.append("completo")
        st = leggi_stato(stato_f)
        ora = time.time()
        for r in da_fare:                     # prima lo stato, poi via i file
            st[r] = dict(st.get(r) or {}, stato="in_corso", inizio_ts=ora)
        if da_fare:
            scrivi_stato(stato_f, st)
        ignote = sorted(n for n in _svuota(spool) - set(RICHIESTE)
                        if not RE_COMPLETO.match(n))
        if ignote:
            log.warning("spool: voci ignote cancellate: %s", ", ".join(ignote[:10]))
        esiti = {}
        for r in da_fare:
            prec = st.get(r) or {}
            minimo = float((c.get("intervallo_min") or {}).get(r, 0))
            if r != "completo" and prec.get("ok") and \
                    time.time() - float(prec.get("fine_ts") or 0) < minimo:
                ok, msg = True, prec.get("msg", "Appena fatto.")
            else:
                try:
                    ok, msg = (segna_completati(cfg, voci) if r == "completo"
                               else LAVORI[r](cfg))
                except Exception as e:            # mai lasciare "in_corso" appeso
                    log.exception("richiesta %s", r)
                    ok, msg = False, f"Errore interno: {e}"
            st = leggi_stato(stato_f)
            st[r] = {"stato": "fatto", "ok": bool(ok), "msg": msg,
                     "inizio_ts": ora, "fine_ts": time.time()}
            if r == "completo":               # la pagina aspetta il SUO soggetto
                st[r]["ids"] = [i for i, _ in voci]
            scrivi_stato(stato_f, st)
            esiti[r] = {"ok": ok, "msg": msg}
            log.info("%s: %s — %s", r, "ok" if ok else "NO", msg)
        return esiti


def main():
    ap = argparse.ArgumentParser(description="SFRO richieste dalle pagine web")
    ap.add_argument("--config", default=str(Path(__file__).parent / "config.yaml"))
    ap.add_argument("--esegui", action="append", choices=list(RICHIESTE),
                    help="esegue la richiesta anche senza file nello spool")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import yaml
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    print(json.dumps(processa(cfg, args.esegui), ensure_ascii=False))


if __name__ == "__main__":
    main()
