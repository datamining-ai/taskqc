"""Effective cost-per-accepted-task (TCO) model and RFQ acceptance-clause generator.

Pure functions `analyze_vendors` and `generate_rfq` mirrored 1:1 in JS.
"""
from __future__ import annotations

from typing import Any


def analyze_vendor(v: dict[str, Any], target: int, max_reworks: int = 3) -> dict[str, Any]:
    price = max(0.0, float(v["price"]))
    first_pass = min(0.9999, max(0.01, float(v["first_pass"])))
    final_yield = min(0.9999, max(0.01, float(v["final_yield"])))
    review_hours = max(0.0, float(v.get("review_hours", 0.2)))
    qa_hourly = max(0.0, float(v.get("qa_hourly", 300.0)))

    # Buyer review waves: wave 0 inspects all delivered items; wave k inspects residual failures
    cumulative_review_fraction = 0.0
    wave_fractions = []
    frac = 1.0
    for _ in range(max_reworks + 1):
        wave_fractions.append(round(frac, 6))
        cumulative_review_fraction += frac
        frac *= (1.0 - first_pass)

    delivery_per_accepted = price / final_yield
    qa_cost_per_accepted = (qa_hourly * review_hours * cumulative_review_fraction) / final_yield
    effective_unit_cost = delivery_per_accepted + qa_cost_per_accepted
    total_budget = effective_unit_cost * target
    delivered_needed = int(-(-target / final_yield // 1))  # ceil(target / final_yield)
    # internal QA total hours for delivered_needed delivered items
    total_qa_hours = delivered_needed * review_hours * cumulative_review_fraction

    return {
        "name": str(v.get("name", "Vendor")),
        "price": round(price, 2),
        "first_pass": first_pass,
        "final_yield": final_yield,
        "review_hours": review_hours,
        "qa_hourly": qa_hourly,
        "max_reworks": max_reworks,
        "delivered_needed_for_target": delivered_needed,
        "delivery_cost_per_accepted": round(delivery_per_accepted, 2),
        "qa_cost_per_accepted": round(qa_cost_per_accepted, 2),
        "effective_unit_cost": round(effective_unit_cost, 2),
        "hidden_overhead_pct": round(100.0 * (effective_unit_cost - price) / max(1e-9, effective_unit_cost), 1),
        "total_budget_for_target": round(total_budget, 0),
        "total_qa_hours": round(total_qa_hours, 1),
        "wave_fractions": wave_fractions,
    }


def analyze_vendors(vendors: list[dict[str, Any]], target: int = 1000, max_reworks: int = 3) -> dict[str, Any]:
    rows = [analyze_vendor(v, target, max_reworks) for v in vendors]
    for r in rows:
        r["rank"] = 0
    ordered = sorted(rows, key=lambda r: r["effective_unit_cost"])
    for i, r in enumerate(ordered, start=1):
        r["rank"] = i
    best = ordered[0] if ordered else None
    return {
        "target": target,
        "max_reworks": max_reworks,
        "vendors": rows,
        "best": best["name"] if best else "",
        "quote_vs_effective_saving_vs_best": (
            round((max(r["effective_unit_cost"] for r in rows) - best["effective_unit_cost"]), 2)
            if len(rows) > 1 and best else 0.0
        ),
    }


DEFAULT_CLAUSES = {
    "passband": True,
    "preset_label": "Closed-book / expert reasoning: 1–5 correct in 8 attempts",
    "golden_nop": True,
    "determinism_3run": True,
    "anti_gaming": True,
    "sha256": True,
    "license_whitelist": True,
    "no_pr_leak": True,
    "trace_provenance": True,
    "network_isolation": True,
    "sampling_pct": 20,
    "max_reworks": 3,
    "pricing_unit": "accepted",  # "accepted" | "delivered"
    "license_scope": "non-exclusive",  # "non-exclusive" | "exclusive" | "buyout"
    "heldout_rotation": True,
}

RFQ_TEXT = {
    "passband": ("Difficulty passband: ", "Difficulty passband self-test: supplier must provide per-task rollout logs and pass counts. Acceptance window: "),
    "golden_nop": ("Golden/NOP precheck", "Reference solution must score 1.0 (100%) and no-op/empty submission must score 0.0 across 2 independent runs."),
    "determinism_3run": ("3-run determinism", "Identical submission graded 3 consecutive times must produce identical per-criterion scores."),
    "anti_gaming": ("Reward-hacking & equivalence tests", "Verifier must catch provided plausible-but-wrong 'guessing' solutions and accept functionally equivalent alternative implementations."),
    "sha256": ("SHA-256 file manifest", "Full file manifest with SHA-256 hashes; hashes must match final delivered bytes with zero stale or missing entries."),
    "license_whitelist": ("License whitelist", "Code and assets restricted to MIT, Apache-2.0, BSD, ISC or verified original authorship. GPL/AGPL/LGPL excluded unless approved in writing."),
    "no_pr_leak": ("Contamination & provenance hygiene", "No public benchmark near-duplicates (numeric paraphrase/translation), and no upstream PR numbers, PR URLs or head commit SHAs in public manifests."),
    "trace_provenance": ("Trajectory provenance (if applicable)", "Raw proxy-captured communication logs (not reconstructed local exports); model thinking signatures preserved byte-identically; failure traces retained, not deleted."),
    "network_isolation": ("Sandbox & network isolation", "Agent container network_mode = no-network by default; tests/verifier mounted read-only during verification and never editable by the agent."),
    "heldout_rotation": ("Private held-out rotation & confidentiality", "Private held-out items are not shared with other buyers for exclusive engagements, and quarterly rotation replaces leaked or saturated items."),
}


def generate_rfq(opts: dict[str, Any] | None = None) -> str:
    cfg = {**DEFAULT_CLAUSES, **(opts or {})}
    lines = [
        "# Post-Training Data / RL Environment Acceptance Specification (RFQ Annex)",
        "",
        "> Generated with taskqc by DataRSI — https://www.datamining.cloud/tools/",
        "",
        "## 1. Commercial & Acceptance Basis",
        f"- **Billing unit**: {'Charged per ACCEPTED item only; rejected/reworked items do not count toward delivery quota.' if cfg['pricing_unit'] == 'accepted' else 'Charged per delivered item (buyer bears scrap risk — see yield SLA below).'}",
        f"- **Maximum rework rounds**: {cfg['max_reworks']} — items still failing after {cfg['max_reworks']} rework rounds are rejected without payment.",
        f"- **Inspection sampling rate**: >= {cfg['sampling_pct']}% random stratified sample per domain (100% automated hash/format/manifest checks).",
        f"- **License & exclusivity scope**: {cfg['license_scope']} — written license grant defines permitted training/evaluation use, downstream derivative model rights, and redistribution restrictions.",
        "",
        "## 2. Machine-Checkable Quality Gates",
    ]
    if cfg.get("passband"):
        lines.append(f"- [ ] **Difficulty passband**: {cfg['preset_label']} — supplier attaches rollout evidence (model version, effort, attempt count, budget, pass counts).")
    for key in ("golden_nop", "determinism_3run", "anti_gaming", "sha256", "license_whitelist", "no_pr_leak", "trace_provenance", "network_isolation", "heldout_rotation"):
        if cfg.get(key):
            title, body = RFQ_TEXT[key]
            lines.append(f"- [ ] **{title}**: {body}")
    lines += [
        "",
        "## 3. Delivery Evidence Package (per batch)",
        "- [ ] `task.toml` manifest + instruction file separated from verifier/solution materials",
        "- [ ] Dockerfile / reproducible environment image with pinned base image tag/digest and measured cold-start time",
        "- [ ] Calibration ledger (JSONL/CSV): model ID, harness commit/version, attempt index, binary/reward score, wall-clock seconds, token usage, failure reason",
        "- [ ] `SHA256SUMS` regenerated after final packaging (verifiable with `taskqc check`)",
        "- [ ] Invalid/rejected historical items retained in ledger with explicit status (no silent deletion of failed calibration runs)",
        "",
        "*Reference check command: `taskqc check ./delivery --format markdown --fail-on error`*",
    ]
    return "\n".join(lines) + "\n"
