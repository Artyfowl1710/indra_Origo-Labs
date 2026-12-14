from datetime import datetime
import json

from hermes_cli.context_savings import recorded_context_savings


def test_compaction_counts_local_and_cloud_models(tmp_path):
    def event(model, before, after, outcome="absorbed"):
        return "2026-12-13 12:00:00,000 INFO micro compaction telemetry: " + json.dumps({
            "event": "micro_compaction", "outcome": outcome, "main_model": model,
            "tokens_before": before, "tokens_after": after,
        }) + "\n"

    (tmp_path / "agent.log").write_text(event("ollama/local", 200, 140) + event("cloud/model", 900, 600))
    (tmp_path / "agent.log.1").write_text(event("cloud/model", 700, 500) + event("cloud/model", 900, 100, "failed"))
    cutoff = datetime(2026, 12, 13).timestamp()
    assert recorded_context_savings(tmp_path, cutoff) == [
        dict(model="cloud/model", before=1600, after=1100, passes=2),
        dict(model="ollama/local", before=200, after=140, passes=1),
    ]
    assert recorded_context_savings(tmp_path, datetime(2026, 12, 14).timestamp()) == []
