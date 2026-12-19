"""Test OFFLINE di sfro_richieste.py (pulsanti "Aggiorna piani" e "Leggi ora
da ASIAIR", 2026-12-09). Niente Drive e niente ASIAIR: sync, pagina e client
sono finti; spool, stato e file del piano stanno in una cartella temporanea.
Nessuna connessione vera: _client e' sempre sostituito.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from pathlib import Path as _P
ROOT = _P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sfro_agent as A
import sfro_mqtt as MQ
import sfro_sessionlog as SL
try:
    import sfro_piani as PI
except ImportError:          # modulo facoltativo: qui sync e' comunque finto
    import types
    PI = sys.modules["sfro_piani"] = types.ModuleType("sfro_piani")
import sfro_richieste as R


def _rete_vietata(self):
    raise RuntimeError("connessione ASIAIR vietata nei test")


A.AsiairControl._client = _rete_vietata

tmp = Path(tempfile.mkdtemp(prefix="sfro-richieste-"))
spool = tmp / "richieste"
spool.mkdir()
dump = tmp / "asiair_plan.json"
cfg = A.load_config(ROOT / "config.example.yaml")
cfg["richieste"] = {"spool_dir": str(spool), "stato_file": str(tmp / "stato.json"),
                    "lock_file": str(tmp / "lock"),
                    "intervallo_min": {"piani": 30, "asiair_plan": 20}}
cfg.setdefault("mqtt", {})["plan_dump_path"] = str(dump)
cfg.setdefault("asiair", {})["enabled"] = True
cfg["asiair"].setdefault("host", "192.0.2.1")


def stato():
    return json.loads((tmp / "stato.json").read_text())


def chiedi(*nomi):
    for n in nomi:
        (spool / n).write_text("contenuto ignorato")


# --- finti Drive / pagina ----------------------------------------------------
chiamate = {"sync": 0, "report": 0}


def finto_sync(cfg):
    chiamate["sync"] += 1
    return {"piani": 20, "letti": 2, "congelati": 18, "senza_soggetto": 0,
            "cambiati": ["IC447_piano_acquisizione.pdf", "LBN1036_piano_acquisizione.pdf"]}


def finto_report(cfg):
    chiamate["report"] += 1
    return {"file": "x", "nights": 1, "frames": 1, "kb": 1}


PI.sync = finto_sync
SL.build_report = finto_report

# --- A) piani: sync + pagina, esito, spool vuoto, voce ignota cancellata ------
chiedi("piani", "altro")
os.symlink("/etc/passwd", spool / "link")
os.mkdir(spool / "cartella")
es = R.processa(cfg)
assert list(es) == ["piani"], es
assert chiamate == {"sync": 1, "report": 1}, chiamate
s = stato()["piani"]
assert s["stato"] == "fatto" and s["ok"] and "IC447, LBN1036" in s["msg"], s
assert not any(spool.iterdir()), list(spool.iterdir())
assert Path("/etc/passwd").exists()
print("A) piani:", s["msg"])

# --- B) doppio clic entro 30 s: niente seconda lettura, esito rinnovato -------
t_prima = s["fine_ts"]
chiedi("piani")
R.processa(cfg)
assert chiamate == {"sync": 1, "report": 1}, chiamate
s2 = stato()["piani"]
assert s2["ok"] and s2["fine_ts"] > t_prima and s2["msg"] == s["msg"], s2
print("B) entro l'intervallo minimo: riusa l'esito, fine_ts aggiornato")

# --- C) Drive giu': esito negativo, pagina non rigenerata --------------------
st = stato(); st["piani"]["fine_ts"] = 0; (tmp / "stato.json").write_text(json.dumps(st))


def sync_giu(cfg):
    raise OSError("Unable to find the server")


PI.sync = sync_giu
chiedi("piani")
R.processa(cfg)
s = stato()["piani"]
assert not s["ok"] and "Drive non raggiungibile" in s["msg"], s
assert chiamate["report"] == 1
print("C) Drive giù:", s["msg"])

# --- D) ASIAIR spento: errore, file del piano intatto -------------------------
vecchio = {"read_ts": 1.0, "read_at": "2026-12-08T22:44:00-06:00", "final": "shutdown",
           "plan": {"plan_name": "Sideris", "targets": []}}
dump.write_text(json.dumps(vecchio))
chiedi("asiair_plan")
R.processa(cfg)
s = stato()["asiair_plan"]
assert not s["ok"] and "ASIAIR non letto" in s["msg"] and "ultima lettura" in s["msg"], s
assert json.loads(dump.read_text()) == vecchio
print("D) ASIAIR spento:", s["msg"])

# --- E) ASIAIR acceso: solo letture, file riscritto senza 'final' -------------


class FintoClient:
    metodi = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def call(self, m, params, max_wait=None):
        FintoClient.metodi.append(m)
        res = {"get_app_state": {"capture": {"is_working": False, "state": "idle", "progress": {}}},
               "get_enabled_plan": [{"plan_name": "Sideris", "targets": [{"id": 1}, {"id": 2}]}],
               "get_wheel_setting": {"names": ["L", "R", "G", "B", "Ha"]}}[m]
        return {"result": res}, []


A.AsiairControl._client = lambda self: FintoClient()
st = stato(); st["asiair_plan"]["fine_ts"] = 0; (tmp / "stato.json").write_text(json.dumps(st))
chiedi("asiair_plan")
R.processa(cfg)
s = stato()["asiair_plan"]
assert s["ok"] and "Sideris" in s["msg"] and "2 target" in s["msg"], s
assert FintoClient.metodi == ["get_app_state", "get_enabled_plan", "get_wheel_setting"], FintoClient.metodi
d = json.loads(dump.read_text())
assert "final" not in d and d["plan"]["plan_name"] == "Sideris" and d["read_ts"] > time.time() - 60, d
assert d["wheel_names"][4] == "Ha"
assert oct(dump.stat().st_mode & 0o777) == "0o644"
print("E) ASIAIR acceso:", s["msg"], "· metodi:", FintoClient.metodi)

# --- F) sfro-mqtt adotta la lettura piu' nuova -------------------------------
pub = MQ.Publisher(cfg, dry=True)
pub.plan_dump_path = str(dump)
pub.plan_snap = {"read_ts": 5.0, "plan": {"plan_name": "vecchio"}}
pub._plan_dump_write()
assert pub.plan_snap["plan"]["plan_name"] == "Sideris", pub.plan_snap
print("F) sfro-mqtt adotta la lettura del pulsante")

# --- G) errore imprevisto: mai "in_corso" appeso -----------------------------
R.LAVORI["piani"] = lambda cfg: 1 / 0
st = stato(); st["piani"]["fine_ts"] = 0; (tmp / "stato.json").write_text(json.dumps(st))
chiedi("piani")
R.processa(cfg)
s = stato()["piani"]
assert s["stato"] == "fatto" and not s["ok"] and "Errore interno" in s["msg"], s
assert oct((tmp / "stato.json").stat().st_mode & 0o777) == "0o644"
print("G) eccezione: stato 'fatto', ok=false")

# --- H) spool vuoto: nessun lavoro, stato invariato --------------------------
prima = (tmp / "stato.json").read_text()
assert R.processa(cfg) == {}
assert (tmp / "stato.json").read_text() == prima
print("H) spool vuoto: niente da fare")
# --- I) Segna completato / Riapri: solo il nome conta, vince il piu' recente --
import sfro_report as RP
cfg.setdefault("report", {})["completati_file"] = str(tmp / "completati.json")
RP.soggetti_noti = lambda cfg: ["NGC 1333", "IC 447"]
i1333, i447 = RP.sogg_id("NGC 1333"), RP.sogg_id("IC 447")
rep_prima = chiamate["report"]
chiedi(f"completo-{i1333}-chiuso")
os.utime(spool / f"completo-{i1333}-chiuso", (1, 1))      # piu' vecchio
chiedi(f"completo-{i1333}-aperto", f"completo-{i447}-chiuso",
       "completo-ffffffffff-chiuso", "completo-ABCDEF0123-chiuso", f"completo-{i447}-forse")
es = R.processa(cfg)
assert list(es) == ["completo"], es
c = json.loads((tmp / "completati.json").read_text())
assert c["NGC 1333"]["v"] == "aperto" and c["IC 447"]["v"] == "chiuso", c
assert set(c) == {"NGC 1333", "IC 447"}, c
s = stato()["completo"]
assert s["ok"] and s["stato"] == "fatto" and i447 in s["ids"] and "ignorate" in s["msg"], s
assert chiamate["report"] == rep_prima + 1
assert not any(spool.iterdir()), list(spool.iterdir())
assert oct((tmp / "completati.json").stat().st_mode & 0o777) == "0o644"
assert RP.leggi_completati(cfg) == c
print("I) completato/riaperto:", s["msg"])

# --- J) soggetto sconosciuto: nessuna modifica, pagina non rigenerata --------
chiedi("completo-0123456789-chiuso")
R.processa(cfg)
s = stato()["completo"]
assert not s["ok"] and "non trovato" in s["msg"], s
assert chiamate["report"] == rep_prima + 1
assert json.loads((tmp / "completati.json").read_text()) == c
print("J) soggetto ignoto:", s["msg"])
print("OK test_richieste")
