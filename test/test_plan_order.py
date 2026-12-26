"""Test OFFLINE (2026-12-26): target e sequenza correnti del piano scelti per
capture_index, non per posizione nell'array. Nessuna connessione all'ASIAIR:
si usa solo la funzione pura Publisher._cur_target_seq su un piano di esempio
con la stessa forma del piano vero del 26/12 (array in ordine di id)."""
import sys

from pathlib import Path as _P
ROOT = _P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sfro_mqtt as M

f = M.Publisher._cur_target_seq


def seq(i, rep, lap=0, en=True, ci=1):
    return {"id": i, "type": "light", "filter": 5, "exp": 300.0, "repeat": rep,
            "lapsed": lap, "enable": en, "capture_index": ci}


def tgt(i, name, ci, en=True, left=1000, seqs=None):
    return {"id": i, "target_name": name, "capture_index": ci, "enable": en,
            "left_time_sec": left, "seqs": seqs or [seq(1, 10)]}


PLAN = {"cur_id": 26, "targets": [
    tgt(24, "NGC 2071", 2, seqs=[seq(1, 92)]),
    tgt(25, "IC 447", 3, en=False, left=0),
    tgt(26, "NGC 1491", 1, seqs=[seq(1, 16)]),
    tgt(27, "M 81", 4, seqs=[seq(1, 40)]),
]}

# A) piano fermo, nessun progresso: cur_id del piano -> NGC 1491 (non targets[0])
t, s = f(PLAN, {})
assert t["target_name"] == "NGC 1491" and s["repeat"] == 16, (t, s)
print("A) senza progresso -> NGC 1491 x16")

# B) progresso per id
t, s = f(PLAN, {"cur_target": {"id": 27, "target_name": "M 81"}})
assert t["target_name"] == "M 81" and s["repeat"] == 40, (t, s)
print("B) cur_target id 27 -> M 81 x40")

# C) progresso con solo il nome
t, _ = f(PLAN, {"cur_target": {"target_name": "NGC 2071"}})
assert t["target_name"] == "NGC 2071", t
print("C) cur_target per nome -> NGC 2071")

# D) senza cur_id e senza progresso: primo abilitato per capture_index
p = {"targets": [dict(x) for x in PLAN["targets"]]}
t, _ = f(p, {})
assert t["target_name"] == "NGC 1491", t
p["targets"][2]["left_time_sec"] = 0          # NGC 1491 completato
t, _ = f(p, {})
assert t["target_name"] == "NGC 2071", t      # non M 81, non IC 447 (disattivato)
print("D) primo abilitato con residuo in ordine capture_index -> NGC 1491, poi NGC 2071")

# E) sequenza: cur_seq.id, cur_id del target, poi prima non finita
tt = tgt(30, "X", 1, seqs=[seq(1, 10, lap=10, ci=1), seq(2, 20, ci=3), seq(3, 30, ci=2)])
assert f({"targets": [tt]}, {"cur_seq": {"id": 2}})[1]["id"] == 2
tt["cur_id"] = 2
assert f({"targets": [tt]}, {})[1]["id"] == 2
del tt["cur_id"]
assert f({"targets": [tt]}, {})[1]["id"] == 3   # seq 1 finita, poi capture_index 2
print("E) sequenza corrente: cur_seq, cur_id, prima non finita per capture_index")

# F) piano vuoto o senza targets: dict vuoti, niente eccezioni
assert f({}, {}) == ({}, {}) and f({"targets": []}, None) == ({}, {})
print("F) piano vuoto -> ({}, {})")
print("OK")
