#!/usr/bin/env python3
"""Validate Ibex OpenSTA reports: finite slack/TNS, no violated checks."""
import math
import re
import sys
from pathlib import Path

prefix, log = map(Path, sys.argv[1:])
try:
    log_text = log.read_text()
    if re.search(r"^(?:Error|Warning):", log_text, re.M):
        raise ValueError("OpenSTA emitted an error or warning")

    metrics = Path(str(prefix) + "-slack.rpt").read_text()
    values = []
    for name in ("SETUP", "MIN"):
        found = re.findall(r"^IBEX_" + name + r"_SLACK (\S+)$", metrics, re.M)
        if len(found) != 1 or not math.isfinite(float(found[0])):
            raise ValueError("missing/nonfinite/duplicate " + name)
        values.append(float(found[0]))
    tns = re.findall(r"^tns max ([-+0-9.eE]+)$", metrics, re.M)
    if len(tns) != 1 or not math.isfinite(float(tns[0])):
        raise ValueError("missing/nonfinite TNS")

    violations = Path(str(prefix) + "-violations.rpt").read_text()
    print(metrics, end="")
    failed = any(v < 0 for v in values) or float(tns[0]) < 0 or bool(
        re.search(r"(?:\(VIOLATED\)|^\S+\s+-[0-9])", violations, re.M)
    )
    print("TIMING FAIL" if failed else "TIMING PASS")
    sys.exit(1 if failed else 0)
except (OSError, ValueError) as exc:
    print("BLOCKED:", exc)
    sys.exit(2)