"""Benchmark gating (Phase 2): keep an upgrade only if it measurably wins.

Rule (Mihir, 2026-12-12): >= +10% improvement on at least one metric AND
<= 5% regression on every other metric. Metrics are lower-is-better unless
suffixed _score (higher-is-better, e.g. test pass rate).
"""
from __future__ import annotations

from typing import Any

MIN_GAIN = 0.10
MAX_REGRESSION = 0.05

def _improvement(before: float, after: float, higher_better: bool) -> float:
    if before == 0:
        return 1.0 if after > before else 0.0
    if higher_better:
        return (after - before) / abs(before)
    return (before - after) / abs(before)

def evaluate(before: dict[str, float], after: dict[str, float]) -> dict[str, Any]:
    gains, regressions = {}, {}
    for k, b in (before or {}).items():
        if k not in (after or {}): continue
        imp = _improvement(float(b), float(after[k]), k.endswith("_score"))
        (gains if imp >= MIN_GAIN else regressions if imp < -MAX_REGRESSION else {}).setdefault(k, imp)
        if imp >= MIN_GAIN: gains[k] = imp
        elif imp < -MAX_REGRESSION: regressions[k] = imp
    # recompute cleanly (single pass classification above kept explicit)
    gains, regressions, neutral = {}, {}, []
    for k, b in (before or {}).items():
        if k not in (after or {}): continue
        imp = _improvement(float(b), float(after[k]), k.endswith("_score"))
        if imp >= MIN_GAIN: gains[k] = round(imp, 4)
        elif imp < -MAX_REGRESSION: regressions[k] = round(imp, 4)
        else: neutral.append(k)
    verdict = bool(gains) and not regressions
    return {"keep": verdict, "gains": gains, "regressions": regressions, "neutral": neutral,
            "rule": f"keep iff >=+{MIN_GAIN:.0%} on >=1 metric and <= {MAX_REGRESSION:.0%} regression on all"}
