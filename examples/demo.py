"""Validate one clean and three corrupted daily partitions and print what fires.

Usage: python examples/demo.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contract_miner.experiment import batches, build  # noqa: E402
from contract_miner.synth import corrupt  # noqa: E402

DAY = 210

for table, cases in [("job_runs", ["start_finish_swap", "queue_wait_shift"]),
                     ("db_capacity", ["used_unit_kib"])]:
    dets = build(table)
    clean = batches(table, (DAY,))[0]
    print(f"\n{table} partition {clean.partition}: {len(clean.df)} rows")
    print(f"  clean: static profiler alarm={dets['profiler'].alarm(clean)}, "
          f"union alarm={dets['union'].alarm(clean)}")
    for name in cases:
        b = corrupt(clean, name)
        fired = dets["union"].fired(b)
        print(f"  {name}: union alarm={bool(fired)}")
        for cid, s, t in fired[:3]:
            print(f"    {cid:42s} score={s:.4g}  threshold={t:.4g}")
