#!/usr/bin/env python3
"""Banco di prova dell'avviso "ASIAIR in attesa" (2026-11-28).

Caso reale: notte 27->28/11, 02:30 TX, ripresa di NGC 2071 in corso senza
interruzioni, ma un solo ciclo dell'agente non ha avuto la conferma
dell'autenticazione sulla 4700 entro 5 s (posa appena chiusa) e ha mandato
"⏳ ASIAIR acceso, in avvio… in attesa che risponda." — falso allarme.

Non tocca nulla di reale: ASIAIR, KASA, tetto e Telegram sono finti, agente in
dry-run, sleep finto. Verifica: secondo tentativo, avviso solo dopo un silenzio
che dura, testo giusto (in avvio solo se la corrente l'ha data l'agente).
"""
import io
import logging
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pathlib import Path as _P
ROOT = _P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # si prova il codice NUOVO, prima del deploy
import sfro_agent as A  # noqa: E402

CFG = A.load_config(Path(str(ROOT / "config.example.yaml")))
CFG["session_log"]["enabled"] = False
CFG["sync_module"]["enabled"] = False
CFG["manual_shutdown_file"] = "/nonexistent/manual_shutdown.json"
TZ = ZoneInfo(CFG["timezone_observatory"])
FILES = {k: Path("/opt/sfro-agent") / v for k, v in CFG.get("files", {}).items()}

N_START = datetime(2026, 11, 27, 18, 40, 0, tzinfo=TZ)
N_END = datetime(2026, 11, 28, 6, 16, 0, tzinfo=TZ)
WHEN = datetime(2026, 11, 28, 2, 30, 10, tzinfo=TZ)   # ora del falso allarme
NIGHT = "2026-11-27"

A.nautical_window = lambda now, loc, tz, depression=12.0, end_margin_minutes=0: (True, N_START, N_END, NIGHT)
_real_dt = A.datetime
_real_time = A.time


class FakeDT(_real_dt):
    @classmethod
    def now(cls, tz=None):
        return WHEN


SNAP_OK = {"reachable": True, "capturing": True, "capture_state": "expose",
           "plan_started": True, "has_plan": True, "plan_name": "NGC 2071",
           "cam_open": True, "focuser_connected": True, "wheel_connected": True,
           "mount_connected": True, "guide_connected": True, "caa_connected": True,
           "flat_open": True}


def fake_asiair(risposte):
    """ASIAIR finto: a ogni snapshot() restituisce la prossima risposta."""
    seq = list(risposte)

    class FakeAsiair:
        available = True
        chiamate = 0

        def __init__(self, cfg):
            self.host = cfg.get("host", "")

        def snapshot(self):
            FakeAsiair.chiamate += 1
            r = seq.pop(0) if seq else {"reachable": False}
            return dict(r)

        def __getattr__(self, name):          # tutto il resto: inerte
            return lambda *a, **k: None

        def plan_left(self):
            return True, 3600, None           # piano vivo, residuo 1 h

        def missing_devices(self, snap):
            return []

        def all_connected(self, snap):
            return True
    return FakeAsiair


def run(name, *, risposte, silenzio_min=None, stato=None, controlli):
    managed = [{"alias": "Asiair", "id": "id-asiair", "state": 1},
               {"alias": "Mount", "id": "id-mount", "state": 1}]
    A._kasa_connect = lambda *a, **k: (types.SimpleNamespace(set_outlet=lambda *x: None),
                                       {"alias": "strip"}, managed, "ON", None)
    A.parse_alpaca = lambda *a, **k: "OPEN"
    A.http_get_json = lambda *a, **k: {}
    A.ping = lambda h: True                   # il box risponde al ping
    A.vpn_diagnose = lambda h, p="": {"asiair_up": True, "vpn_up": True, "cause": ""}
    Fake = fake_asiair(risposte)
    A.AsiairControl = Fake
    A.Telegram = lambda *a, **k: None
    dormito = []
    A.time = types.SimpleNamespace(time=_real_time.time, monotonic=_real_time.monotonic,
                                   sleep=lambda s: dormito.append(s))
    A.datetime = FakeDT

    state = {"night_id": NIGHT, "nautical_announced": True,
             "imaging_active": True, "plan_name": "NGC 2071"}
    if silenzio_min is not None:
        state["asiair_unreach_night"] = NIGHT
        state["asiair_unreach_since"] = (WHEN - timedelta(minutes=silenzio_min)).isoformat()
    state.update(stato or {})

    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    A.log.addHandler(h)
    A.log.setLevel(logging.INFO)
    try:
        A.run_cycle(CFG, state, FILES, dry_run=True)
    finally:
        A.log.removeHandler(h)
        A.datetime = _real_dt
        A.time = _real_time
    out = buf.getvalue()
    ok = True
    for descr, cond in controlli(out, state, dormito, Fake.chiamate):
        print(f"[{'OK ' if cond else 'KO '}] {name}: {descr}")
        ok &= bool(cond)
    if not ok:
        print("      log:", " | ".join(l for l in out.splitlines() if l.strip()))
    return ok


TG_ATTESA = "[dry-run TG] ⏳ ASIAIR"
res = []

# 1. il caso del 28/11: primo tentativo muto, secondo ok
res.append(run("1. box occupato", risposte=[{"reachable": False}, SNAP_OK],
               controlli=lambda out, st, dorm, n: [
                   ("riprova una volta dopo 10 s", n == 2 and dorm[:1] == [10.0]),
                   ("nessun avviso di attesa", TG_ATTESA not in out),
                   ("conteggio silenzio non armato", "asiair_unreach_since" not in st),
                   ("log del secondo tentativo", "secondo tentativo" in out)]))

# 2. muto due volte, prima osservazione: arma il conteggio, non avvisa
res.append(run("2. primo ciclo muto", risposte=[{"reachable": False}] * 2,
               controlli=lambda out, st, dorm, n: [
                   ("nessun avviso", TG_ATTESA not in out),
                   ("conteggio armato", st.get("asiair_unreach_since") is not None)]))

# 3. muto da 3 min: ancora sotto soglia
res.append(run("3. muto da 3 min", risposte=[{"reachable": False}] * 2, silenzio_min=3,
               controlli=lambda out, st, dorm, n: [
                   ("nessun avviso", TG_ATTESA not in out)]))

# 4. muto da 6 min, corrente non data dall'agente
res.append(run("4. muto da 6 min", risposte=[{"reachable": False}] * 2, silenzio_min=6,
               controlli=lambda out, st, dorm, n: [
                   ("avviso 'non risponde da 6 min'",
                    "ASIAIR non risponde da 6 min" in out),
                   ("niente 'in avvio'", "in avvio" not in out),
                   ("cadenza registrata", st.get("last_wait_ts") is not None)]))

# 5. muto da 6 min dopo l'accensione fatta dall'agente
res.append(run("5. appena acceso dall'agente", risposte=[{"reachable": False}] * 2,
               silenzio_min=6,
               stato={"asiair_power_on_ts": (WHEN - timedelta(minutes=6)).isoformat()},
               controlli=lambda out, st, dorm, n: [
                   ("avviso 'in avvio'", "ASIAIR acceso 6 min fa, in avvio" in out)]))

# 6. avviso gia' dato 4 min fa: cadenza di 10 min rispettata
res.append(run("6. cadenza", risposte=[{"reachable": False}] * 2, silenzio_min=20,
               stato={"last_wait_ts": (WHEN - timedelta(minutes=4)).isoformat()},
               controlli=lambda out, st, dorm, n: [
                   ("nessuna ripetizione", TG_ATTESA not in out)]))

print("\nESITO:", "TUTTO OK" if all(res) else "CI SONO FALLIMENTI",
      f"({sum(res)}/{len(res)})")
sys.exit(0 if all(res) else 1)
