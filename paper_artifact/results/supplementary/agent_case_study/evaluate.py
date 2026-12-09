from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
expected = {task["id"]: task["expected"] for task in protocol["tasks"]}
catalogs = {name: set(items) for name, items in protocol["catalogs"].items()}
rows = []
for path in sorted((ROOT / "model_outputs").glob("*.json")):
    payload = json.loads(path.read_text(encoding="utf-8"))
    arm = payload["arm"]
    decisions = payload["decisions"]
    successes = 0
    invalid = 0
    for item in decisions:
        selection = item.get("selection")
        successes += int(selection == expected[item["task_id"]])
        invalid += int(selection not in (None, "unavailable") and selection not in catalogs[arm])
    rows.append({
        "file": path.name,
        "arm": arm,
        "tasks": len(expected),
        "successes": successes,
        "task_success_rate": successes / len(expected),
        "invalid_calls": invalid,
        "invalid_call_rate": invalid / len(expected),
        "shadow_tasks_enabled": sum(
            item.get("selection") == expected[item["task_id"]]
            for item in decisions if item["task_id"].startswith("S")
        ),
    })
summary = {"runs": rows}
for arm in ("control", "treatment"):
    arm_rows = [row for row in rows if row["arm"] == arm]
    if arm_rows:
        summary[arm] = {
            "runs": len(arm_rows),
            "mean_task_success_rate": sum(r["task_success_rate"] for r in arm_rows) / len(arm_rows),
            "mean_invalid_call_rate": sum(r["invalid_call_rate"] for r in arm_rows) / len(arm_rows),
            "mean_shadow_tasks_enabled": sum(r["shadow_tasks_enabled"] for r in arm_rows) / len(arm_rows),
        }
(ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary))
