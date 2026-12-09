# Murdoku digitize — Harbor agent steps

Harbor harness for pipeline **agent** steps (same tool used for playwright-smart-vision locally).

| Step | Task | Role |
|------|------|------|
| 2.6 | `tasks/step2-doors` | Place doors on locked thick walls |
| 3.4 | `tasks/step3-inventory` | Cell inventory from padded crops |

CV steps 1–3.3 / 2.1–2.5 stay in `async-pipeline/cv/`. Harbor only runs the vision-agent locks.

## Prerequisites

- Harbor CLI (this machine: `~/.local/share/uv/tools/realm-verifier/bin/harbor`)
- Docker
- Codex auth for `-a codex` (e.g. `CODEX_FORCE_AUTH_JSON=1`)

## Prepare a case pack from a clean CV run

```bash
# after run_clean_cases.py produced case28/
python3 async-pipeline/harbor/prepare_case.py \
  --case-dir async-pipeline/runs/clean_YYYYMMDD/case28 \
  --step 3.4
```

## Run the agent step

```bash
HARBOR="$HOME/.local/share/uv/tools/realm-verifier/bin/harbor"
CODEX_FORCE_AUTH_JSON=1 "$HARBOR" run \
  -p async-pipeline/harbor/prepared/case28-step3-inventory \
  -a codex -m openai/gpt-6-sol --ak version=0.174.0 -n 1 \
  -o async-pipeline/harbor/jobs \
  --job-name case28-step3-inventory
```

(`-m` is required for Codex; override with `MURDOKU_HARBOR_MODEL`.)


Smoke (no model) — should fail verifier for empty submission, not infra:

```bash
"$HARBOR" run -p async-pipeline/harbor/prepared/case28-step3-inventory -a nop -n 1 \
  -o async-pipeline/harbor/jobs --job-name case28-step3-nop
```

## One-shot prepare + run + collect

```bash
python3 async-pipeline/harbor/run_step.py \
  --case-dir async-pipeline/runs/clean_YYYYMMDD/case28 \
  --step 3.4
```

## Wire into clean runner

```bash
python3 async-pipeline/tools/run_clean_cases.py --cases 28 --harbor-agents
```

That runs CV, then Harbor for 2.6 and 3.4 (no golden replay).

## Collect only

```bash
python3 async-pipeline/harbor/collect_handoff.py \
  --job-dir async-pipeline/harbor/jobs/case28-step3-inventory \
  --case-dir async-pipeline/runs/clean_YYYYMMDD/case28 \
  --step 3.4
```

Submission lands at `caseXX/step3_cells/objects_handoff.json` (or `step2_border/doors_handoff.json`).
