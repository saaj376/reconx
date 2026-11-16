"""Fail closed; evidence pointers alone never approve a production release."""

import json
from pathlib import Path
from datetime import datetime, timezone

root = Path(__file__).resolve().parents[1]
data = json.loads((root / "reports/readiness/gates.json").read_text())
gates = data.get("gates", [])


def require(condition, message):
    if not condition:
        raise SystemExit(message)


require(
    {g["id"] for g in gates} == {f"G{i}" for i in range(7)},
    "All seven gates are required",
)
require(len(gates) == 7, "Duplicate gates are not allowed")
for gate in gates:
    require(
        gate.get("status") == "approved", f"{gate['id']}: owner approval is outstanding"
    )
    require(
        gate.get("signed_off_by") and gate.get("owner") and gate.get("approved_at"),
        f"{gate['id']}: missing accountable sign-off",
    )
    require(gate.get("evidence"), f"{gate['id']}: missing evidence")
    approved = datetime.fromisoformat(gate["approved_at"])
    require(
        approved.tzinfo is not None and approved <= datetime.now(timezone.utc),
        f"{gate['id']}: invalid approval timestamp",
    )
require(data.get("production_ready") is True, "Production readiness is not approved")
