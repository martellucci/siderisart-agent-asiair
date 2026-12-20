#!/usr/bin/env python3
"""Fine anticipata della notte (2026-12-20): con end_margin_minutes la notte
OPERATIVA finisce N minuti prima dell'alba nautica; senza margine nulla cambia."""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sfro_agent as A  # noqa: E402

TZ = ZoneInfo("America/Chicago")
LOC = {"latitude": 31.5, "longitude": -99.4}

ref = datetime(2026, 12, 21, 3, 0, tzinfo=TZ)
in0, s0, e0, n0 = A.nautical_window(ref, LOC, TZ, 12)
in20, s20, e20, n20 = A.nautical_window(ref, LOC, TZ, 12, 20)
assert in0 and in20 and n0 == n20 and s0 == s20
assert abs((e0 - e20) - timedelta(minutes=20)) < timedelta(seconds=1), (e0, e20)

# 10' prima dell'alba vera: senza margine e' ancora notte, con 20' no
t = e0 - timedelta(minutes=10)
assert A.nautical_window(t, LOC, TZ, 12)[0]
w = A.nautical_window(t, LOC, TZ, 12, 20)
assert not w[0] and w[1] > t, w        # fuori notte, prossima = stasera

# 1' prima della fine anticipata: ancora notte, stessa notte
assert A.nautical_window(e20 - timedelta(minutes=1), LOC, TZ, 12, 20)[3] == n0

# l'inizio della notte non si sposta
t = s0 + timedelta(minutes=1)
assert A.nautical_window(t, LOC, TZ, 12, 20)[:2] == (True, s0)

print("OK test_end_margin")
