"""Aggregate estimated context sizes from existing compaction telemetry."""
from datetime import datetime
import json
import re

_MARKER = "micro compaction telemetry: "


def recorded_context_savings(log_dir, cutoff):
    by_model = {}
    for path in log_dir.glob("agent.log*"):
        if not re.fullmatch(r"agent\.log(?:\.\d+)?", path.name) or path.is_symlink():
            continue
        try:
            with path.open(encoding="utf-8", errors="replace") as log:
                for line in log:
                    prefix, separator, payload = line.partition(_MARKER)
                    if not separator:
                        continue
                    try:
                        timestamp = datetime.fromisoformat(prefix[:23]).timestamp()
                        event = json.loads(payload)
                    except (ValueError, OverflowError, OSError):
                        continue
                    if timestamp < cutoff or not isinstance(event, dict):
                        continue
                    if event.get("event") != "micro_compaction" or event.get("outcome") != "absorbed":
                        continue
                    model = event.get("main_model")
                    before, after = event.get("tokens_before"), event.get("tokens_after")
                    if not isinstance(model, str) or not model or any(
                        type(value) is not int or value < 0 for value in (before, after)
                    ):
                        continue
                    row = by_model.setdefault(model, dict(model=model, before=0, after=0, passes=0))
                    row["before"] += before
                    row["after"] += after
                    row["passes"] += 1
        except OSError:
            continue
    return sorted(by_model.values(), key=lambda row: row["model"])
