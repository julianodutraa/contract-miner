Your contract was validated against 60 clean, known good daily partitions of each table.
Below is the evidence. 'falsified' lists constraints that clean data violates, with the
worst violation rate and one violating row. 'vacuous' lists constraints whose where
clause matched no row in any partition, so they can never fire.

{
 "job_runs": {
  "falsified": [
   {
    "id": "llm.try_number_min",
    "constraint": {
     "id": "llm.try_number_min",
     "kind": "range",
     "column": "try_number",
     "min": 1,
     "max": null
    },
    "partitions_violated": 60,
    "partitions_checked": 60,
    "max_violation_rate": 0.0683,
    "example_violating_row": {
     "run_id": "2026-06-13-000004",
     "run_date": "2026-06-13",
     "dag_id": "export_reports",
     "task_id": "export_reports.join_3",
     "status": "upstream_failed",
     "try_number": 0,
     "max_tries": 3,
     "started_at": null,
     "finished_at": null,
     "duration_s": null,
     "queue_wait_s": null,
     "rows_in": null,
     "rows_out": null
    }
   }
  ],
  "vacuous": [
   "llm.passthrough_rows_equal"
  ]
 },
 "db_capacity": {
  "falsified": [
   {
    "id": "llm.free_pct_formula",
    "constraint": {
     "id": "llm.free_pct_formula",
     "kind": "equals_expr",
     "column": "free_pct",
     "a": "allocated_bytes",
     "op": "sub",
     "b": "used_bytes",
     "tol_abs": 0.1
    },
    "partitions_violated": 60,
    "partitions_checked": 60,
    "max_violation_rate": 1.0,
    "example_violating_row": {
     "snapshot_date": "2026-05-01",
     "snapshot_ts": 1777593600,
     "db_name": "db01",
     "tablespace": "DATA",
     "autoextend": true,
     "allocated_bytes": 402653184000,
     "used_bytes": 339470510290,
     "max_bytes": 1687979527767,
     "free_pct": 15.69
    }
   }
  ],
  "vacuous": []
 }
}

Return the full revised contract for both tables, in the same JSON format and the same
constraint language as before, with nothing before or after the JSON. Fix or drop what the
evidence shows is wrong, keep what it does not contradict, and add constraints if the evidence
teaches you something new about the data. Do not encode exact magnitudes that will grow.