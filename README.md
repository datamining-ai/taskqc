# taskqc

> The acceptance & QA toolkit for post-training data and RL environments — by **[DataRSI](https://www.datamining.cloud)**.
>
> Catch leaked golden patches, gameable verifiers, out-of-window tasks, synthetic-looking agent traces, and noise-level leaderboard claims **before** they waste your rollout budget or fail buyer acceptance.

[中文说明](README.zh-CN.md) · [Live browser tools (no install)](https://www.datamining.cloud/tools/) · [Rule reference](docs/rules.md) · [GitHub Action guide](docs/github-action.md)

![License](https://img.shields.io/badge/license-MIT-blue) ![Python](https://img.shields.io/badge/python-3.11%2B-orange) ![Dependencies](https://img.shields.io/badge/runtime%20dependencies-zero-brightgreen)


### Live browser tools (100% client-side)

Zero-upload decision & benchmark tools (pure parameter clicks, nothing to upload):

| Tool | Direct link |
| --- | --- |
| Benchmark Rankings & Comparison Radar | https://www.datamining.cloud/tools/benchmark-radar/ |
| Model Weakness Diagnosis | https://www.datamining.cloud/tools/model-gaps/ |
| Eval & Data Blueprint Advisor | https://www.datamining.cloud/tools/eval-advisor/ |

Offline QA tools (files stay on your machine in browser memory):

| Tool | Direct link |
| --- | --- |
| Task Package QA (TC001–TC015) | https://www.datamining.cloud/tools/package-check/ |
| Passband & GRPO Signal Filter | https://www.datamining.cloud/tools/passband/ |
| Agent Trace Audit | https://www.datamining.cloud/tools/trace-audit/ |
| Benchmark Significance & Sample Size | https://www.datamining.cloud/tools/significance/ |
| Effective Cost per Accepted Task (TCO) & RFQ Generator | https://www.datamining.cloud/tools/tco/ |

---

## Why this exists

Teams buying or building post-training data and RL environments keep running into the **same six acceptance failures**:

1. **Wrong difficulty window** — tasks are either saturated (all models pass) or impossible (all models fail). Worse: for RL with GRPO, when all *k* rollouts of a single policy get identical rewards, **group advantage = 0** and the sample contributes **zero gradient**.
2. **Judge non-determinism & reward hacking** — reference solution doesn't score 1, no-op isn't 0, the same answer scores differently on 3 runs, tests are writable or copied into the agent image, or the verifier trusts a self-reported `"passed"` field.
3. **Answer & provenance leakage** — upstream `pull_request` numbers or `head_commit_hash` in `task.toml` / manifests let anyone download the golden patch from public GitHub. Rubric point weights inside `instruction.md` invite point-maximizing hacks.
4. **Broken packaging & stale manifests** — `SHA256SUMS` not regenerated after an edit (one wrong entry rejects the whole batch), unpinned `FROM python:latest` images, public network left open on no-network tasks, missing difficulty calibration.
5. **Synthetic or inflated agent trajectories** — tool calls without responses, repeated `"Please continue."` auto-prompts, thinking-block cryptographic signatures stripped (`"..."`), suspiciously clean 20-call runs with zero tool errors, base64 blobs inflating per-token billing, or near-duplicate traces resold twice.
6. **Confusing noise with progress** — a model scores **+1.8pp** on a 150-task public set and gets declared the winner. With paired correlation ρ=0.5 and baseline p=0.62, detecting a true **2pp** edge at 80% power requires **~4,570 tasks**, not 200. And "Vendor A is $120/unit vs Vendor B at $200/unit" ignores that A's low first-pass yield forces your own staff to re-review every item 3 times — making A **2.1× more expensive per accepted task**.

`taskqc` turns these into **one zero-dependency CLI, a GitHub Action with SARIF inline PR annotations, and a privacy-safe browser toolkit**.

## Quick start (30 seconds)

```bash
# Install locally (zero runtime dependencies, Python 3.11+)
pip install git+https://github.com/datamining-ai/taskqc.git
# or from a local clone:
pip install -e .

taskqc --version
taskqc rules --lang zh
```

Try it immediately on bundled synthetic fixtures:

```bash
# 1) Lint a clean vs intentionally broken Harbor task package
taskqc check examples/good-task
taskqc check examples/bad-task --lang zh

# 2) Pass-rate window + GRPO group-signal + model Jaccard distances
taskqc passband examples/eval-code5x5.csv --preset code25 --reject-csv rejected-tasks.csv
taskqc passband examples/eval-rollouts-long.csv --preset hle8

# 3) Agent trajectory authenticity & token-billing audit
taskqc trace examples/traces.jsonl --format markdown

# 4) Leaderboard significance & sample-size power
taskqc power --paired examples/eval-results-wide.csv --model-a Kimi-K3 --model-b GLM-5.2
taskqc power --p 0.62 --delta 0.02 --rho 0.5 --n 200

# 5) Effective cost per ACCEPTED task + RFQ acceptance clauses
taskqc tco \
  --vendor "name=LowQuote,price=120,first_pass=0.45,final_yield=0.6,review_hours=0.35,qa_hourly=300" \
  --vendor "name=PreCalibrated,price=200,first_pass=0.9,final_yield=0.96,review_hours=0.15,qa_hourly=300" \
  --target 1000 --rfq-out rfq-acceptance-annex.md
```

No-install browser version (runs 100% client-side; your private files never leave your machine):
`https://www.datamining.cloud/tools/`

## Subcommands at a glance

| Subcommand | Who uses it most | What it checks / computes |
|---|---|---|
| `taskqc check` | Harness / data engineers, suppliers | `TC001`–`TC015`: Harbor layout, `task.toml` parsing, missing verifier/Dockerfile, **PR number & `head_commit_hash` leaks**, rubric/solution leakage in instructions, `solution`/`tests` baked into Docker image, `chmod 777` tests, public network mode, `eval()` / self-reported `passed` verifiers, **SHA256SUMS mismatches & missing files**, GPL/AGPL/LGPL copyleft, uncalibrated difficulty, tight/missing agent timeout, floating `:latest` base image. Outputs `text` / `json` / `markdown` / **SARIF v2.1.0**. |
| `taskqc passband` | RL post-training researchers, eval leads | Passband presets (`hle8` 1–5/8, `code25` <70% overall & non-saturated top model, `tbs3` avg@k<0.7, `math10` ~10% band, `custom`), **Wilson 95% CIs**, **GRPO non-degenerate group ratio** (only computed when k≥2 attempts per model exist; never misreports single-run leaderboards as 0%), 10-bin pass-rate histogram, pairwise **Jaccard distance matrix**, and **one-command CSV export of rejected task IDs** (`--reject-csv`). |
| `taskqc trace` | Procurement QA, trajectory buyers | OpenAI `tool_calls` and Anthropic `tool_use` / `thinking.signature` parsing; tool rounds, user turns, unique tools, ID-paired call/response rate, **auto-continue ratio** (`Continue.` / `继续`), **signature integrity** (`TR005`), **zero-error over-cleaning warning** (`TR007`), **base64 billing inflation** (`TR008`), and **exact + shingle-Jaccard near-duplicate trace detection** (`TR009`). Reports estimated **clean billable tokens** after removing duplicates and base64. |
| `taskqc power` | Eval / benchmark teams | Exact **McNemar test** on discordant pairs (`b`, `c`) + paired 95% CI from per-task model results, OR **planning mode** (`--p --delta --rho --n`) computing statistical power, 95% CI half-width, single-run margin of error, and exact minimum N for 80%/90% power. |
| `taskqc tco` | Procurement, vendor managers | Compares vendors on **effective cost per accepted unit** = delivery cost ÷ final yield + buyer QA re-review labor across up to `max_reworks` review waves. Generates a ready-to-attach **RFQ acceptance specification** (`--rfq-out rfq.md`) with Golden/NOP, 3-run determinism, hash manifest, license whitelist and rework limits. |

## Use in CI: GitHub Action + SARIF Code Scanning

Run `taskqc` on every pull request to your benchmark or RL-environment repository so leaked PR SHAs or broken `SHA256SUMS` are caught **before merge**, annotated inline on files, and uploaded to GitHub Code Scanning:

```yaml
name: taskqc
on: [pull_request]
permissions:
  contents: read
  security-events: write
jobs:
  qa:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: datamining-ai/taskqc@v0.1.0
        with:
          paths: "tasks"
          fail-on: "error"
          sarif-file: "taskqc.sarif"
      - uses: github/codeql-action/upload-sarif@v3
        if: always()
        with:
          sarif_file: "taskqc.sarif"
```

Full guide (including PR sticky comments and pre-commit hooks): **[docs/github-action.md](docs/github-action.md)**.

## Privacy & anti-leakage design

- **Zero network calls** at runtime: the CLI never uploads your tasks, prompts, verifiers or trajectories anywhere. Run it on air-gapped private evaluation pools.
- **Browser tools also run locally**: parsing, hashing (WebCrypto SHA-256), ZIP decompression (`DecompressionStream`) and statistics run inside your browser tab.
- **Public samples vs private pools**: never publish upstream PR numbers or `head_commit_hash` in public sample repos — they expose golden patches (that's literally rule `TC005`). Keep public demos physically separate from commercial private held-out sets.

## Input formats

### `taskqc passband` CSV / JSONL
- **Long format CSV**: `task_id,model,pass,n` (or `pass_rate`) — multiple rows per `(task_id, model)` are averaged into per-model pass rates with total attempts `n`.
- **Wide format CSV**: `task_id,ModelA,ModelB,ModelC` — values `0`/`1` or rates `0.4`.
- **JSONL**: `{"task_id": "t1", "model": "m", "pass": 1}` or aggregated `{"task_id": "t1", "model": "m", "pass_rate": 0.375, "n": 8}`.

### `taskqc trace` JSONL
One JSON object per line with a `"messages"` array in OpenAI chat-completions format (`role: assistant` + `tool_calls[]`, `role: tool` + `tool_call_id`) or Anthropic messages format (`content` blocks of `type: tool_use`, `tool_result`, `thinking` with `signature`, or `redacted_thinking`).

## Development

```bash
python -m unittest discover -s tests -v
```

Zero third-party runtime or test dependencies.

## About DataRSI & commercial delivery

DataRSI builds original, expert-authored task data and executable RL environments for frontier models and agents — coding/SWE, terminal & science, agent tool use, multimodal reasoning, and vertical domains (PCB/EDA, game engineering, math/physics/finance/law).

Commercial deliveries follow the same acceptance discipline this toolkit measures: supplier pre-calibrated difficulty windows with rollout evidence, deterministic verifiers tested against reward-hacking samples, hash-synced manifests, license whitelisting, and optional private held-out rotation.

- Website: https://www.datamining.cloud
- Browser tools: https://www.datamining.cloud/tools/
- Email: contact@datamining.cloud

## License

MIT — see [LICENSE](LICENSE). Built by **DataRSI**.
