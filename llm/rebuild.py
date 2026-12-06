"""Rebuild the deterministic files in llm/ from code: the original prompt, the
falsification evidence for contract v1, and the repair prompt sent to the model.

The model replies (proposals_v1.json, proposals_v2.json) are the only files in
this folder that cannot be rebuilt; they are stored verbatim.

Usage: python llm/rebuild.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from contract_miner.detector import Detector  # noqa: E402
from contract_miner.experiment import CAL, batches, load_proposals  # noqa: E402
from contract_miner.feedback import evidence, repair_prompt  # noqa: E402
from contract_miner.synth import DB_CAPACITY_SCHEMA, JOB_RUNS_SCHEMA, SCHEMAS, batch  # noqa: E402


def sch(s):
    return "\n".join(f"- {k}: {v}" for k, v in s.items())


def build_prompt() -> str:
    jr = batch("job_runs", 30).df.sample(15, random_state=3).sort_values("run_id")
    dc = batch("db_capacity", 30).df.sample(12, random_state=3).sort_index()
    return f"""# Task: propose data quality constraints (a data contract) for two tables

You are a senior data engineer. Two tables are loaded once per day as a daily
partition. For each table, propose the constraints that every correct daily
partition must satisfy. Use only the schema descriptions and the sample rows
below, plus your general engineering knowledge of what these columns mean.
Prefer constraints that encode meaning (relationships between columns, valid
domains, keys) over guesses about exact numeric magnitudes, because volumes and
sizes grow over time. Each daily partition is validated on its own, and the
validator receives the partition date as a string (YYYY-MM-DD).

## Constraint language (JSON, closed set of kinds)

Every constraint is an object with a unique string "id", a "kind", and the
fields for that kind. Any constraint may carry an optional "where" list of
conditions (ANDed) restricting which rows it applies to; each condition is
{{"column": c, "op": one of ==, !=, >=, <=, >, <, in, not_in, is_null, not_null,
"value": v}} (value is a list for in / not_in, omitted for is_null / not_null).
Rows where an input column is null are skipped by every kind except not_null.

- not_null: {{"column"}}
- range: {{"column", "min" (or null), "max" (or null)}}
- in_set: {{"column", "values": [...]}}
- compare: {{"left", "op" (==, !=, >=, <=, >, <), "right", optional "right_scale", optional "right_offset"}}
  meaning left op right * right_scale + right_offset, row by row
- equals_expr: {{"column", "a", "op" (sub, add, mul, div), "b", optional "scale", optional "tol_abs", optional "tol_rel"}}
  meaning column equals scale * (a op b) within tol_abs + tol_rel * |scale * (a op b)|
- partition_match: {{"column"}} meaning the column equals the partition date string
- unique: {{"columns": [...]}} meaning that combination of columns has no duplicate rows
- row_count: {{"min" (or null), "max" (or null)}} on the number of rows in the partition

## Table job_runs (one row per orchestrator task attempt)

{sch(JOB_RUNS_SCHEMA)}

Sample rows (CSV):

{jr.to_csv(index=False)}
## Table db_capacity (hourly tablespace capacity snapshots, one partition per day)

{sch(DB_CAPACITY_SCHEMA)}

Sample rows (CSV):

{dc.to_csv(index=False)}
## Output

Return only a JSON object of the form {{"job_runs": [constraints...], "db_capacity": [constraints...]}}
with no commentary before or after it. Aim for the constraints you actually believe; do not pad.
"""


def main():
    (HERE / "prompt.md").write_text(build_prompt())
    ev = {}
    for t in ("job_runs", "db_capacity"):
        cal = batches(t, tuple(CAL))
        d = Detector("llm_v1", load_proposals("v1")[t]).validate(set(SCHEMAS[t])).calibrate(cal)
        ev[t] = evidence(d, cal)
    (HERE / "feedback_evidence_v1.json").write_text(json.dumps(ev, indent=1, default=str))
    (HERE / "repair_prompt_v2.md").write_text(repair_prompt(ev))
    print("rebuilt prompt.md, feedback_evidence_v1.json, repair_prompt_v2.md")


if __name__ == "__main__":
    main()
