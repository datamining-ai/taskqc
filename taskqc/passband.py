"""Passband difficulty-window and RL signal analyzer.

Core `analyze_records(records, preset=..., ...)` is pure and mirrored 1:1 in JS.
Each record is a dict with keys:
  task_id: str, model: str, value: float (0..1 pass or mean reward), n: int (attempts), steps: optional float
"""
from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass, field
from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "hle8": {
        "label": "Closed-book reasoning: 1–5 correct in 8 attempts",
        "min_rate": 0.125, "max_rate": 0.625, "mode": "single_model", "model": "auto", "n": 8,
    },
    "code25": {
        "label": "Code / SWE: overall <70%, top model >=1 pass and not 100%",
        "min_rate": 0.0, "max_rate": 0.70, "mode": "code_multi",
    },
    "tbs3": {
        "label": "Scientific / agentic: mean avg@k < 0.7 and non-trivial",
        "min_rate": 0.0, "max_rate": 0.70, "mode": "mean_lt",
    },
    "math10": {
        "label": "Frontier math: ~10% pass band (5%–20%)",
        "min_rate": 0.05, "max_rate": 0.20, "mode": "single_model", "model": "auto", "n": 8,
    },
    "custom": {
        "label": "Custom pass-rate window",
        "min_rate": 0.125, "max_rate": 0.625, "mode": "single_model", "model": "auto", "n": 8,
    },
}


def parse_bool_float(v: Any) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    s = str(v).strip().lower()
    if s in ("true", "yes", "pass", "passed", "1"):
        return 1.0
    if s in ("false", "no", "fail", "failed", "0"):
        return 0.0
    return float(s)


def parse_input(text: str, fmt: str = "auto") -> list[dict[str, Any]]:
    """Accept CSV/TSV (long or wide format) or JSONL and return normalized records."""
    s = text.strip()
    if not s:
        return []
    first = s.splitlines()[0].strip()
    is_json = fmt == "jsonl" or (fmt == "auto" and (first.startswith("{") or first.startswith("[")))
    records: list[dict[str, Any]] = []
    if is_json:
        lines = s.splitlines() if first.startswith("{") else None
        items = json.loads(s) if lines is None else [json.loads(l) for l in lines if l.strip()]
        for item in items:
            tid = str(item.get("task_id", item.get("id", item.get("task", ""))))
            if "results" in item and isinstance(item["results"], dict):
                for m, v in item["results"].items():
                    records.append({"task_id": tid, "model": str(m), "value": parse_bool_float(v if not isinstance(v, dict) else v.get("pass_rate", 0)), "n": int(v.get("n", 1)) if isinstance(v, dict) else 1})
                continue
            m = str(item.get("model", item.get("model_id", "model")))
            val = item.get("pass", item.get("pass_rate", item.get("score", item.get("value", 0))))
            val = parse_bool_float(val)
            n = int(item.get("n", item.get("attempts", 1)))
            rec = {"task_id": tid, "model": m, "value": val, "n": n}
            if "steps" in item:
                try:
                    rec["steps"] = float(item["steps"])
                except Exception:
                    pass
            records.append(rec)
        return _merge_records(records)

    delim = "\t" if first.count("\t") > first.count(",") else ("," if "," in first else ";")
    reader = list(csv.reader(io.StringIO(s), delimiter=delim))
    header = [h.strip() for h in reader[0]]
    hl = [h.lower() for h in header]
    # Long format if model column exists
    if "model" in hl or "model_id" in hl:
        ti = next((i for i, h in enumerate(hl) if h in ("task_id", "task", "id")), 0)
        mi = hl.index("model") if "model" in hl else hl.index("model_id")
        vi = next((i for i, h in enumerate(hl) if h in ("pass", "pass_rate", "value", "score", "correct")), None)
        ni = next((i for i, h in enumerate(hl) if h in ("n", "attempts", "k")), None)
        si = hl.index("steps") if "steps" in hl else None
        for row in reader[1:]:
            if len(row) <= max(ti, mi) or not row[ti].strip():
                continue
            val = parse_bool_float(row[vi]) if vi is not None and vi < len(row) and row[vi].strip() != "" else 0.0
            n = int(row[ni]) if ni is not None and ni < len(row) and row[ni].strip() else 1
            rec = {"task_id": row[ti].strip(), "model": row[mi].strip(), "value": val, "n": n}
            if si is not None and si < len(row) and row[si].strip():
                try:
                    rec["steps"] = float(row[si])
                except Exception:
                    pass
            records.append(rec)
        return _merge_records(records)
    # Wide format: first col task_id, remaining cols model names
    ti = 0
    for row in reader[1:]:
        if not row or not row[ti].strip():
            continue
        tid = row[ti].strip()
        for j in range(1, len(header)):
            if j < len(row) and row[j].strip() != "":
                records.append({"task_id": tid, "model": header[j], "value": parse_bool_float(row[j]), "n": 1})
    return _merge_records(records)


def _merge_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge multiple attempt rows for (task_id, model) into weighted mean + total attempts."""
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for r in records:
        key = (str(r["task_id"]), str(r["model"]))
        if key not in buckets:
            buckets[key] = {"task_id": key[0], "model": key[1], "sum": 0.0, "n": 0, "steps_sum": 0.0}
            order.append(key)
        b = buckets[key]
        n = max(1, int(r.get("n", 1)))
        b["sum"] += float(r["value"]) * n
        b["n"] += n
        if "steps" in r:
            b["steps_sum"] += float(r["steps"]) * n
    out = []
    for key in order:
        b = buckets[key]
        rec = {"task_id": b["task_id"], "model": b["model"], "value": round(b["sum"] / b["n"], 6), "n": b["n"]}
        if b["steps_sum"] > 0:
            rec["steps"] = round(b["steps_sum"] / b["n"], 2)
        out.append(rec)
    return out


def wilson_ci(p: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, round(center - half, 4)), min(1.0, round(center + half, 4)))


def jaccard_distance(vec_a: list[int], vec_b: list[int]) -> float:
    union = sum(1 for a, b in zip(vec_a, vec_b) if a or b)
    if union == 0:
        return 0.0
    inter = sum(1 for a, b in zip(vec_a, vec_b) if a and b)
    return round(1.0 - inter / union, 4)


def analyze_records(
    records: list[dict[str, Any]],
    preset: str = "hle8",
    model: str | None = None,
    min_rate: float | None = None,
    max_rate: float | None = None,
) -> dict[str, Any]:
    if preset not in PRESETS:
        preset = "custom"
    cfg = dict(PRESETS[preset])
    if min_rate is not None:
        cfg["min_rate"] = min_rate
    if max_rate is not None:
        cfg["max_rate"] = max_rate
    target_model = model or cfg.get("model") or "auto"

    # group by task
    tasks_map: dict[str, list[dict[str, Any]]] = {}
    task_order: list[str] = []
    models_set: set[str] = set()
    for r in records:
        tid, m = str(r["task_id"]), str(r["model"])
        if tid not in tasks_map:
            tasks_map[tid] = []
            task_order.append(tid)
        tasks_map[tid].append(r)
        models_set.add(m)
    models = sorted(models_set)
    if target_model == "auto" or target_model not in models:
        # pick model with most attempts (the rollout policy), tie-break alphabetical
        attempt_totals = {m: sum(r["n"] for r in records if r["model"] == m) for m in models}
        target_model = sorted(models, key=lambda m: (-attempt_totals[m], m))[0] if models else ""

    task_results = []
    for tid in task_order:
        rows = tasks_map[tid]
        by_model = {r["model"]: r for r in rows}
        vals = [r["value"] for r in rows]
        mean_rate = sum(vals) / len(vals) if vals else 0.0
        best_row = max(rows, key=lambda r: r["value"]) if rows else None
        best_rate = best_row["value"] if best_row else 0.0
        best_model = best_row["model"] if best_row else ""
        trow = by_model.get(target_model)
        target_rate = trow["value"] if trow else mean_rate
        target_n = trow["n"] if trow else 0

        if cfg["mode"] == "single_model":
            rate_to_test = target_rate
            in_band = (cfg["min_rate"] - 1e-9) <= rate_to_test <= (cfg["max_rate"] + 1e-9)
            if rate_to_test < cfg["min_rate"] - 1e-9:
                reason = "too_hard" if rate_to_test == 0 else "below_window"
            elif rate_to_test > cfg["max_rate"] + 1e-9:
                reason = "saturated" if rate_to_test == 1 else "above_window"
            else:
                reason = "in_band"
        else:
            rate_to_test = mean_rate
            min_n = min((r["n"] for r in rows), default=1)
            top_model_rate = max((r["value"] for r in rows), default=0.0)
            if preset == "code25":
                # overall mean pass rate in (0, 0.70); top model must not be saturated at 100% when multi-attempt
                base_ok = (mean_rate > 1e-9) and (mean_rate < cfg["max_rate"] - 1e-9) and (mean_rate >= cfg["min_rate"])
                top_ok = (top_model_rate < 1.0 - 1e-9) if min_n >= 2 else True
                in_band = bool(base_ok and top_ok)
                if not in_band:
                    if mean_rate == 0:
                        reason = "too_hard"
                    elif mean_rate >= cfg["max_rate"] - 1e-9:
                        reason = "saturated"
                    elif not top_ok:
                        reason = "top_model_saturated"
                    else:
                        reason = "out_of_band"
                else:
                    reason = "in_band"
            else:
                in_band = (cfg["min_rate"] - 1e-9) <= mean_rate < (cfg["max_rate"] - 1e-9)
                if not in_band:
                    if mean_rate >= cfg["max_rate"] - 1e-9:
                        reason = "saturated"
                    elif mean_rate <= cfg["min_rate"] + 1e-9:
                        reason = "too_hard"
                    else:
                        reason = "out_of_band"
                else:
                    reason = "in_band"

        non_degenerate_models = sum(1 for r in rows if r["n"] >= 2 and 1e-9 < r["value"] < 1 - 1e-9)
        ci_low, ci_high = wilson_ci(target_rate, max(1, target_n))
        task_results.append({
            "task_id": tid,
            "mean_rate": round(mean_rate, 4),
            "target_rate": round(target_rate, 4),
            "best_rate": round(best_rate, 4),
            "best_model": best_model,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "in_band": bool(in_band),
            "reason": reason,
            "non_degenerate_models": non_degenerate_models,
            "model_rates": {r["model"]: round(r["value"], 4) for r in rows},
        })

    total = len(task_results)
    in_band_count = sum(1 for t in task_results if t["in_band"])
    # GRPO zero-advantage proxy: average per-model fraction of tasks where 0 < pass_rate < 1.
    # Only well-defined when models have k>=2 attempts per task; otherwise None (needs multi-sample rollouts).
    per_model_signal = []
    for m in models:
        mrows = [r for r in records if r["model"] == m and r["n"] >= 2]
        if len(mrows) >= max(1, total // 4):
            nd = sum(1 for r in mrows if 1e-9 < r["value"] < 1 - 1e-9)
            per_model_signal.append(nd / len(mrows))
    grpo_signal_pct = round(100.0 * sum(per_model_signal) / len(per_model_signal), 2) if per_model_signal else None
    nontrivial_pct = round(100.0 * sum(1 for t in task_results if 1e-9 < t["mean_rate"] < 1 - 1e-9) / total, 2) if total else 0.0

    # Histogram 10 bins (0-10%, ..., 90-100%)
    hist = [0] * 10
    for t in task_results:
        idx = min(9, int(t["target_rate"] * 10))
        hist[idx] += 1

    # Pairwise model comparisons on tasks both models attempted (binary >0.5 pass by default threshold)
    # For continuous pass rates (avg@k), use rounded pass indicator >= 0.5 and document it
    jmatrix: list[list[float]] = []
    for ma in models:
        ra = {r["task_id"]: r["value"] for r in records if r["model"] == ma}
        row_j = []
        for mb in models:
            rb = {r["task_id"]: r["value"] for r in records if r["model"] == mb}
            common = sorted(set(ra) & set(rb))
            va = [1 if ra[k] >= 0.5 else 0 for k in common]
            vb = [1 if rb[k] >= 0.5 else 0 for k in common]
            row_j.append(jaccard_distance(va, vb))
        jmatrix.append(row_j)

    steps_vals = [r["steps"] for r in records if "steps" in r]
    reasons_count = {
        k: sum(1 for t in task_results if t["reason"] == k)
        for k in ("in_band", "too_hard", "below_window", "above_window", "saturated", "out_of_band", "top_model_saturated")
    }
    ci_low_all, ci_high_all = wilson_ci(in_band_count / total if total else 0.0, total)
    return {
        "preset": preset,
        "label": cfg["label"],
        "target_model": target_model,
        "models": models,
        "min_rate": cfg["min_rate"],
        "max_rate": cfg["max_rate"],
        "total_tasks": total,
        "in_band_count": in_band_count,
        "in_band_pct": round(100.0 * in_band_count / total, 2) if total else 0.0,
        "in_band_ci": [ci_low_all, ci_high_all],
        "grpo_signal_pct": grpo_signal_pct,
        "nontrivial_pct": nontrivial_pct,
        "histogram": hist,
        "jaccard_models": models,
        "jaccard_matrix": jmatrix,
        "reasons": reasons_count,
        "avg_steps": round(sum(steps_vals) / len(steps_vals), 1) if steps_vals else None,
        "tasks": task_results,
    }
