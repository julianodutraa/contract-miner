# Task: propose data quality constraints (a data contract) for two tables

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
{"column": c, "op": one of ==, !=, >=, <=, >, <, in, not_in, is_null, not_null,
"value": v} (value is a list for in / not_in, omitted for is_null / not_null).
Rows where an input column is null are skipped by every kind except not_null.

- not_null: {"column"}
- range: {"column", "min" (or null), "max" (or null)}
- in_set: {"column", "values": [...]}
- compare: {"left", "op" (==, !=, >=, <=, >, <), "right", optional "right_scale", optional "right_offset"}
  meaning left op right * right_scale + right_offset, row by row
- equals_expr: {"column", "a", "op" (sub, add, mul, div), "b", optional "scale", optional "tol_abs", optional "tol_rel"}
  meaning column equals scale * (a op b) within tol_abs + tol_rel * |scale * (a op b)|
- partition_match: {"column"} meaning the column equals the partition date string
- unique: {"columns": [...]} meaning that combination of columns has no duplicate rows
- row_count: {"min" (or null), "max" (or null)} on the number of rows in the partition

## Table job_runs (one row per orchestrator task attempt)

- run_id: string, primary key of a task attempt
- run_date: string YYYY-MM-DD, the daily partition the row belongs to
- dag_id: string, orchestrator DAG name
- task_id: string, '<dag_id>.<kind>_<n>' where kind is filter, join, passthrough or aggregate
- status: string, final state of the attempt
- try_number: int, attempt number of the final try
- max_tries: int, retry budget configured on the DAG
- started_at: float epoch seconds UTC, when the task started executing
- finished_at: float epoch seconds UTC, when the task stopped executing
- duration_s: float seconds the task executed
- queue_wait_s: float seconds the task waited in the executor queue before starting
- rows_in: float, rows read by the task
- rows_out: float, rows written by the task

Sample rows (CSV):

run_id,run_date,dag_id,task_id,status,try_number,max_tries,started_at,finished_at,duration_s,queue_wait_s,rows_in,rows_out
2026-01-31-000080,2026-01-31,build_features,build_features.join_3,success,1,5,1769869389.0,1769869657.0,268.0,19.0,92091.0,155727.0
2026-01-31-000081,2026-01-31,refresh_dims,refresh_dims.passthrough_2,success,1,1,1769870113.0,1769870189.0,76.0,13.8,42565.0,42565.0
2026-01-31-000101,2026-01-31,ingest_events,ingest_events.passthrough_0,success,1,3,1769824173.0,1769824393.0,220.0,11.0,66189.0,66189.0
2026-01-31-000151,2026-01-31,ingest_events,ingest_events.filter_0,success,2,3,1769820155.0,1769820364.0,209.0,10.8,163820.0,98726.0
2026-01-31-000188,2026-01-31,vacuum_stats,vacuum_stats.aggregate_3,success,1,5,1769822432.0,1769823425.0,993.0,17.7,116227.0,705.0
2026-01-31-000210,2026-01-31,ingest_events,ingest_events.aggregate_1,success,1,3,1769887110.0,1769887219.0,109.0,16.1,71651.0,2679.0
2026-01-31-000272,2026-01-31,sync_catalog,sync_catalog.filter_3,success,1,3,1769826836.0,1769826972.0,136.0,27.6,3774.0,1419.0
2026-01-31-000323,2026-01-31,ingest_events,ingest_events.aggregate_3,success,1,3,1769823192.0,1769823582.0,390.0,48.1,24960.0,328.0
2026-01-31-000362,2026-01-31,build_features,build_features.filter_0,success,1,5,1769819408.0,1769819859.0,451.0,20.6,59809.0,48028.0
2026-01-31-000406,2026-01-31,compact_parquet,compact_parquet.filter_2,success,1,1,1769833427.0,1769835035.0,1608.0,29.7,185736.0,149719.0
2026-01-31-000461,2026-01-31,ingest_events,ingest_events.filter_3,success,2,3,1769823721.0,1769824292.0,571.0,13.8,213543.0,203290.0
2026-01-31-000486,2026-01-31,ingest_events,ingest_events.join_1,success,2,3,1769853123.0,1769853511.0,388.0,9.0,52253.0,62796.0
2026-01-31-000506,2026-01-31,vacuum_stats,vacuum_stats.passthrough_0,success,1,5,1769855562.0,1769855929.0,367.0,25.5,55443.0,55443.0
2026-01-31-000515,2026-01-31,export_reports,export_reports.filter_3,success,1,3,1769823167.0,1769823273.0,106.0,126.8,56213.0,48257.0
2026-01-31-000630,2026-01-31,build_features,build_features.join_1,success,2,5,1769820176.0,1769820576.0,400.0,42.7,76406.0,108418.0

## Table db_capacity (hourly tablespace capacity snapshots, one partition per day)

- snapshot_date: string YYYY-MM-DD, the daily partition the row belongs to
- snapshot_ts: int epoch seconds UTC, hourly snapshot time
- db_name: string, database identifier
- tablespace: string, tablespace name
- autoextend: bool, whether the tablespace grows automatically
- allocated_bytes: int, bytes currently allocated to the tablespace
- used_bytes: int, bytes currently used inside the allocation
- max_bytes: int, hard ceiling the allocation may grow to
- free_pct: float, percentage of the allocation that is free

Sample rows (CSV):

snapshot_date,snapshot_ts,db_name,tablespace,autoextend,allocated_bytes,used_bytes,max_bytes,free_pct
2026-01-31,1769821200,db02,DATA,True,399431958528,336031208743,2087547594912,15.87
2026-01-31,1769817600,db03,TEMP,False,753158428876,406559549087,753158428876,46.02
2026-01-31,1769871600,db05,INDEX,False,637292655023,328254546382,637292655023,48.49
2026-01-31,1769850000,db06,INDEX,True,82678120448,69862787383,422214466238,15.5
2026-01-31,1769824800,db08,DATA,True,231928233984,188307556682,1265750024887,18.81
2026-01-31,1769878800,db09,INDEX,True,476741369856,386536330792,2327547057270,18.92
2026-01-31,1769889600,db09,INDEX,True,476741369856,388202757904,2327547057270,18.57
2026-01-31,1769821200,db10,DATA,True,386547056640,322150219224,2189838363460,16.66
2026-01-31,1769900400,db10,DATA,True,386547056640,319034193300,2189838363460,17.47
2026-01-31,1769835600,db10,TEMP,True,206158430208,169609260814,1153580844667,17.73
2026-01-31,1769839200,db10,TEMP,True,206158430208,168856341805,1153580844667,18.09
2026-01-31,1769886000,db10,TEMP,True,206158430208,167204611942,1153580844667,18.9

## Output

Return only a JSON object of the form {"job_runs": [constraints...], "db_capacity": [constraints...]}
with no commentary before or after it. Aim for the constraints you actually believe; do not pad.
