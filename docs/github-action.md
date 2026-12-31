# Using taskqc in GitHub Actions and pre-commit

`taskqc` fits the way engineering teams already work: run it on every pull request to your benchmark or RL-environment repository so broken manifests and leaked provenance are blocked **before merge**.

## Option 1 — Composite GitHub Action with SARIF Code Scanning

`action.yml` in this repository runs `taskqc check`, writes a summary into the GitHub Job Summary, enforces `--fail-on`, and exports SARIF v2.1.0.

```yaml
# .github/workflows/taskqc.yml
name: taskqc-package-qa
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read
  security-events: write

jobs:
  taskqc:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run taskqc
        uses: datamining-ai/taskqc@v0.1.0
        with:
          paths: "tasks"
          fail-on: "error"
          sarif-file: "taskqc-results.sarif"
      - name: Upload SARIF to GitHub Code Scanning
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: "taskqc-results.sarif"
```

Once uploaded to Code Scanning, each `TC0xx` finding appears as an inline annotation on the offending line of `task.toml`, `instruction.md`, `Dockerfile` or `SHA256SUMS` in the pull request "Files changed" tab.

> Note: if you vendor this repository or use a different ref/tag, point `uses:` at `datamining-ai/taskqc@<commit-sha>` or your fork.

## Option 2 — Sticky PR comment with Markdown report

```yaml
      - name: Generate Markdown QA report
        run: |
          python -m pip install git+https://github.com/datamining-ai/taskqc.git
          taskqc check tasks --format markdown > taskqc-report.md
      - name: Comment PR
        uses: marocchino/sticky-pull-request-comment@v2
        if: always()
        with:
          path: taskqc-report.md
```

## Option 3 — pre-commit hook

Add to `.pre-commit-config.yaml` in your task repository:

```yaml
repos:
  - repo: https://github.com/datamining-ai/taskqc
    rev: v0.1.0
    hooks:
      - id: taskqc-check
        args: ["--fail-on", "warning"]
```

Note: pre-commit passes changed file paths (`task.toml`, `instruction.md`, etc.) to hooks. If you want whole-directory checks per changed `task.toml`, wrap `taskqc check $(dirname "$1")` in a local hook script, or use the GitHub Action above which scans directories directly.

## CLI exit codes

- `--fail-on never` (default): exits `0` even with findings — useful for report-only rollouts.
- `--fail-on error`: exits `1` when any `severity: error` finding exists.
- `--fail-on warning`: exits `1` on `error` or `warning`.
- Exit code `2`: invalid path or input file error.
