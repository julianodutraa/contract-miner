# Provenance of the LLM proposals

Both contracts were written by a Claude Sonnet model running as an isolated
subagent with no access to the repository: it saw only the prompt files in this
folder. It never saw the corruption suite, the evaluation code or any label.

1. `prompt.md` was given to the model. Its reply, verbatim, is `proposals_v1.json`.
   The 15 job_runs sample rows it saw happen to all be successful runs (random
   sample of one partition, kept as drawn), which is typical of what a human
   reviewer pastes into a ticket and is the source of one wrong belief.
2. `proposals_v1.json` was calibrated on 60 clean partitions per table.
   `feedback_evidence_v1.json` is what the calibration found (falsified and
   vacuous constraints, one violating row each), and `repair_prompt_v2.md` is the
   message built from it by `contract_miner/feedback.py`.
3. The same model session received `repair_prompt_v2.md`. Its reply, verbatim, is
   `proposals_v2.json`.

The evaluation never calls a model: it replays these files, so every number in
`eval/results.json` is reproducible offline.

`python llm/rebuild.py` regenerates `prompt.md`, `feedback_evidence_v1.json` and
`repair_prompt_v2.md` byte for byte from the code; only the two model replies are
stored artifacts.
