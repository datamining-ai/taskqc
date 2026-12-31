"""taskqc command-line interface."""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from . import __version__
from .check import RULES, check_files, discover_task_roots, read_task_dir, read_task_zip
from .models import Finding, Severity, format_terminal, summarize, to_json_report, to_markdown_report, to_sarif
from .passband import PRESETS, analyze_records, parse_input
from .power import paired_analysis, planning_analysis
from .tco import analyze_vendors, generate_rfq
from .trace import audit_traces, parse_jsonl

WEB_BASE = "https://www.datamining.cloud/tools/"


def _localize(findings: list[Finding], lang: str) -> list[Finding]:
    if lang != "zh":
        return findings
    zh_titles = {r.rule_id: r.title_zh for r in RULES}
    for f in findings:
        if f.rule_id in zh_titles:
            f.title = zh_titles[f.rule_id]
    return findings


def _emit(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def cmd_check(args: argparse.Namespace) -> int:
    all_findings: list[Finding] = []
    all_specs = list(RULES)
    targets: list[tuple[str, dict[str, str], dict[str, str]]] = []

    def is_task_root(p: Path) -> bool:
        return (p / "task.toml").is_file()

    for raw in args.paths:
        p = Path(raw)
        if not p.exists():
            sys.stderr.write(f"error: path not found: {raw}\n")
            return 2
        if p.is_file() and p.suffix.lower() == ".zip":
            files, hashes, _ = read_task_zip(p.read_bytes())
            targets.append((p.name, files, hashes))
        elif p.is_dir():
            if is_task_root(p) and not args.recursive:
                files, hashes = read_task_dir(p)
                targets.append((p.name, files, hashes))
            else:
                roots = discover_task_roots(p)
                if not roots and is_task_root(p):
                    roots = [p]
                if not roots:
                    # treat directory itself as a task package for flexible layouts
                    roots = [p]
                for r in roots:
                    files, hashes = read_task_dir(r)
                    label = r.name if len(roots) == 1 else str(r.relative_to(p.parent))
                    targets.append((label, files, hashes))
        else:
            sys.stderr.write(f"error: expected a task directory or .zip: {raw}\n")
            return 2

    per_task = []
    for label, files, hashes in targets:
        fs = check_files(files, hashes)
        for f in fs:
            f.task = label
        fs = _localize(fs, args.lang)
        all_findings.extend(fs)
        per_task.append({"task": label, "summary": summarize(fs)})

    if args.format == "json":
        text = to_json_report("taskqc check", all_findings, {"tasks_checked": len(targets), "per_task": per_task, "web": WEB_BASE + "package-check/"})
    elif args.format == "markdown":
        text = to_markdown_report("taskqc check", all_findings, {"tasks_checked": len(targets), "web": WEB_BASE + "package-check/"})
    elif args.format == "sarif":
        text = to_sarif("taskqc", all_findings, all_specs, uri_base=args.uri_base)
    else:
        header = f"taskqc check v{__version__} — {len(targets)} task package(s) inspected\n\n"
        text = header + format_terminal(all_findings, color=(not args.no_color) and sys.stdout.isatty())

    _emit(text, args.out)
    s = summarize(all_findings)
    fail = (args.fail_on == "error" and s["error"] > 0) or (args.fail_on == "warning" and (s["error"] + s["warning"]) > 0)
    return 1 if fail else 0


def cmd_passband(args: argparse.Namespace) -> int:
    text = Path(args.file).read_text(encoding="utf-8-sig")
    records = parse_input(text)
    res = analyze_records(records, preset=args.preset, model=args.model, min_rate=args.min, max_rate=args.max)
    if args.format == "json":
        _emit(json.dumps(res, ensure_ascii=False, indent=2), args.out)
    elif args.format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["task_id", "in_band", "reason", "target_rate", "mean_rate", "best_rate", "ci_low", "ci_high"])
        for t in res["tasks"]:
            w.writerow([t["task_id"], int(t["in_band"]), t["reason"], t["target_rate"], t["mean_rate"], t["best_rate"], t["ci_low"], t["ci_high"]])
        _emit(buf.getvalue(), args.out)
    else:
        lines = [
            f"taskqc passband — preset: {res['preset']} ({res['label']})",
            f"Target model: {res['target_model']} | Models compared: {', '.join(res['models'])}",
            f"Tasks analyzed: {res['total_tasks']}",
            f"In-band: {res['in_band_count']}/{res['total_tasks']} ({res['in_band_pct']}%, 95% CI {res['in_band_ci'][0]*100:.1f}%–{res['in_band_ci'][1]*100:.1f}%)",
            (f"Non-degenerate (GRPO group-signal) rollout groups: {res['grpo_signal_pct']}%" if res['grpo_signal_pct'] is not None else "GRPO group-signal: N/A (need k>=2 attempts per model per task)") + f" | Non-trivial tasks: {res['nontrivial_pct']}%",
            "",
            "Target pass-rate histogram (10% bins):",
            "  " + "  ".join(f"{i*10:>2}-{i*10+10:<2}%: {c}" for i, c in enumerate(res["histogram"])),
            "",
            "Flagged tasks (out of acceptance window):",
        ]
        flagged = [t for t in res["tasks"] if not t["in_band"]]
        if flagged:
            for t in flagged[:50]:
                lines.append(f"  {t['task_id']:<28} target={t['target_rate']*100:5.1f}%  mean={t['mean_rate']*100:5.1f}%  best={t['best_rate']*100:5.1f}%  [{t['reason']}]")
            if len(flagged) > 50:
                lines.append(f"  ... and {len(flagged)-50} more (use --reject-csv to export all)")
        else:
            lines.append("  (none — all tasks inside window)")
        lines += ["", f"Run in browser: {WEB_BASE}passband/"]
        _emit("\n".join(lines), args.out)

    if args.reject_csv:
        with open(args.reject_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["task_id", "reason", "target_rate", "mean_rate", "best_rate", "best_model"])
            for t in res["tasks"]:
                if not t["in_band"]:
                    w.writerow([t["task_id"], t["reason"], t["target_rate"], t["mean_rate"], t["best_rate"], t["best_model"]])
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    traces = parse_jsonl(Path(args.file).read_text(encoding="utf-8-sig"))
    cfg = {}
    if args.turn_metric:
        cfg["turn_metric"] = args.turn_metric
    if args.min_turns is not None:
        cfg["min_turns"] = args.min_turns
    if args.min_tools is not None:
        cfg["min_unique_tools"] = args.min_tools
    res = audit_traces(traces, cfg)
    if args.format == "json":
        _emit(json.dumps(res, ensure_ascii=False, indent=2), args.out)
    elif args.format == "markdown":
        s = res["summary"]
        lines = [
            "# Agent Trajectory Audit Report (taskqc by DataRSI)", "",
            f"- Traces: {s['total']}, Passed: {s['passed']} ({s['pass_rate']}%), Duplicates: {s['duplicates']}",
            f"- Signature issues: {s['signature_issues']}, Auto-prompt ratio issues: {s['auto_prompt_issues']}, Base64 inflation issues: {s['base64_inflation_issues']}",
            f"- Estimated tokens: raw {s['raw_tokens_est']:,} vs clean billable (no dup/base64) {s['clean_tokens_est']:,} ({s['saved_tokens_pct']}% reduction)",
            "", "| Trace | Pass | Tool rounds | User turns | Unique tools | Pairing | Auto ratio | Flags |", "|---|---|---|---|---|---|---|---|",
        ]
        for r in res["traces"]:
            codes = ", ".join(f["code"] for f in r["flags"] if f["severity"] != "info") or "—"
            lines.append(f"| {r['id']} | {'✅' if r['passed'] else '❌'} | {r['tool_rounds']} | {r['user_turns']} | {r['unique_tools']} | {r['pairing_rate']*100:.0f}% | {r['machine_ratio']*100:.0f}% | {codes} |")
        _emit("\n".join(lines) + "\n", args.out)
    else:
        s = res["summary"]
        lines = [
            f"taskqc trace — {s['total']} trajectory(ies) audited",
            f"Passed: {s['passed']}/{s['total']} ({s['pass_rate']}%) | Duplicates: {s['duplicates']}",
            f"Avg tool rounds: {s['avg_tool_rounds']} | Avg user turns: {s['avg_user_turns']} | Avg unique tools: {s['avg_unique_tools']}",
            f"Flags — signature:{s['signature_issues']} auto-prompt:{s['auto_prompt_issues']} base64:{s['base64_inflation_issues']}",
            f"Token estimate — raw: {s['raw_tokens_est']:,} → clean billable (dedup + strip base64): {s['clean_tokens_est']:,} (-{s['saved_tokens_pct']}%)",
            "",
        ]
        for r in res["traces"]:
            status = "PASS" if r["passed"] else "FAIL"
            lines.append(f"{status}  {r['id']}  (rounds={r['tool_rounds']}, user={r['user_turns']}, tools={r['unique_tools']}, pair={r['pairing_rate']*100:.0f}%)")
            for f in r["flags"]:
                if f["severity"] != "info":
                    lines.append(f"      [{f['severity'].upper()}] {f['code']}: {f['msg']}")
        _emit("\n".join(lines), args.out)
    return 1 if (args.fail_on and res["summary"]["passed"] < res["summary"]["total"]) else 0


def cmd_power(args: argparse.Namespace) -> int:
    if args.paired:
        text = Path(args.paired).read_text(encoding="utf-8-sig")
        recs = parse_input(text)
        if args.model_a and args.model_b:
            a_map = {r["task_id"]: r["value"] for r in recs if r["model"] == args.model_a}
            b_map = {r["task_id"]: r["value"] for r in recs if r["model"] == args.model_b}
            keys = sorted(set(a_map) & set(b_map))
            pairs = [(1 if a_map[k] >= 0.5 else 0, 1 if b_map[k] >= 0.5 else 0) for k in keys]
        else:
            # wide CSV: task_id,colA,colB
            rows = [l for l in text.splitlines() if l.strip()]
            header = next(csv.reader([rows[0]]))
            ma = args.model_a or header[1]
            mb = args.model_b or header[2]
            ia, ib = header.index(ma), header.index(mb)
            pairs = []
            for r in csv.reader(rows[1:]):
                if len(r) > max(ia, ib):
                    pairs.append((1 if float(r[ia]) >= 0.5 else 0, 1 if float(r[ib]) >= 0.5 else 0))
        b = sum(1 for x, y in pairs if x == 1 and y == 0)
        c = sum(1 for x, y in pairs if x == 0 and y == 1)
        res = paired_analysis(b, c, len(pairs), alpha=args.alpha)
    else:
        res = planning_analysis(args.p, args.delta, args.rho, args.n, alpha=args.alpha)

    if args.format == "json":
        _emit(json.dumps(res, ensure_ascii=False, indent=2), args.out)
    else:
        if res["mode"] == "paired":
            lines = [
                f"taskqc power (paired) — {res['n_tasks']} paired tasks",
                f"A-only wins (b): {res['b']} | B-only wins (c): {res['c']} | Net diff: {res['diff_pp']:+.2f}pp",
                f"95% CI for diff: [{res['ci95_pp'][0]:+.2f}pp, {res['ci95_pp'][1]:+.2f}pp]",
                f"Exact McNemar p = {res['mcnemar_p']:.6f} (alpha={res['alpha']}) -> {'STATISTICALLY SIGNIFICANT' if res['significant'] else 'NOT SIGNIFICANT (could be noise)'}",
                f"Sample size for 80% power at observed delta: ~{res['required_n_for_observed_delta_80pct']} paired tasks",
            ]
        else:
            lines = [
                f"taskqc power (planning) — p={res['p_base']:.3f}, delta={res['delta_pp']:.2f}pp, rho={res['rho']:.2f}, N={res['n_tasks']}",
                f"Power at N={res['n_tasks']}: {res['power']*100:.1f}% (alpha={res['alpha']})",
                f"95% CI half-width on paired difference: ±{res['ci95_halfwidth_pp']:.2f}pp",
                f"Single-model single-run margin of error on N={res['n_tasks']}: ±{res['single_run_moe_pp']:.2f}pp",
                f"Minimum tasks needed: N(80% power) = {res['required_n_80']}, N(90% power) = {res['required_n_90']}",
            ]
        lines.append(f"Interactive version: {WEB_BASE}significance/")
        _emit("\n".join(lines), args.out)
    return 0


def _parse_kv_list(items: list[str]) -> list[dict[str, str]]:
    out = []
    for item in items:
        parts = item.split(",")
        d: dict[str, str] = {}
        for part in parts:
            if "=" in part:
                k, v = part.split("=", 1)
                d[k.strip()] = v.strip()
        out.append(d)
    return out


def cmd_tco(args: argparse.Namespace) -> int:
    if args.vendors_json:
        spec = json.loads(Path(args.vendors_json).read_text(encoding="utf-8"))
        vendors = spec["vendors"]
        target = args.target if args.target is not None else spec.get("target", 1000)
    else:
        vendors = []
        for d in _parse_kv_list(args.vendor):
            vendors.append({
                "name": d.get("name", f"Vendor {len(vendors)+1}"),
                "price": float(d.get("price", 100)),
                "first_pass": float(d.get("first_pass", 0.8)),
                "final_yield": float(d.get("final_yield", 0.9)),
                "review_hours": float(d.get("review_hours", 0.2)),
                "qa_hourly": float(d.get("qa_hourly", 300)),
            })
        target = args.target if args.target is not None else 1000

    res = analyze_vendors(vendors, target=target, max_reworks=args.max_reworks)
    if args.format == "json":
        _emit(json.dumps(res, ensure_ascii=False, indent=2), args.out)
    else:
        lines = [f"taskqc tco — target {target} accepted items (max {args.max_reworks} reworks)", ""]
        for r in sorted(res["vendors"], key=lambda x: x["rank"]):
            lines.append(
                f"#{r['rank']} {r['name']}: quoted {r['price']}/unit -> effective {r['effective_unit_cost']}/ACCEPTED unit "
                f"(delivery {r['delivery_cost_per_accepted']} + internal QA {r['qa_cost_per_accepted']}, hidden {r['hidden_overhead_pct']}%)"
            )
            lines.append(f"     Total budget: {r['total_budget_for_target']:,.0f} | Delivered needed: {r['delivered_needed_for_target']} | Buyer QA hours: {r['total_qa_hours']}")
        _emit("\n".join(lines), args.out)

    if args.rfq_out:
        rfq = generate_rfq({
            "pricing_unit": args.pricing_unit,
            "license_scope": args.license_scope,
            "max_reworks": args.max_reworks,
            "sampling_pct": args.sampling_pct,
        })
        Path(args.rfq_out).write_text(rfq, encoding="utf-8")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    if args.json:
        _emit(json.dumps([r.to_dict() for r in RULES], ensure_ascii=False, indent=2), args.out)
    else:
        lines = [f"taskqc rules — {len(RULES)} package lint rules (web: {WEB_BASE}package-check/)"]
        for r in RULES:
            title = r.title_zh if args.lang == "zh" else r.title_en
            why = r.why_zh if args.lang == "zh" else r.why_en
            lines.append(f"{r.rule_id} [{r.default_severity.upper():7}] {title}\n        {why}")
        _emit("\n".join(lines), args.out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="taskqc",
        description="Acceptance & QA toolkit for post-training data and RL environments — by DataRSI (https://www.datamining.cloud).",
    )
    p.add_argument("--version", action="version", version=f"taskqc {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    pc = sub.add_parser("check", help="Lint Harbor task packages (structure, leaks, reward hacking, hashes, licenses)")
    pc.add_argument("paths", nargs="+", help="Task directory, batch directory, or .zip archive")
    pc.add_argument("--recursive", action="store_true", help="Force discovery of nested task.toml roots")
    pc.add_argument("--format", choices=["text", "json", "markdown", "sarif"], default="text")
    pc.add_argument("--fail-on", choices=["error", "warning", "never"], default="never", help="Exit code 1 threshold (for CI)")
    pc.add_argument("--out", help="Write report to file instead of stdout")
    pc.add_argument("--uri-base", default="", help="Path prefix for SARIF artifact URIs")
    pc.add_argument("--lang", choices=["en", "zh"], default="en")
    pc.add_argument("--no-color", action="store_true")
    pc.set_defaults(func=cmd_check)

    pp = sub.add_parser("passband", help="Analyze pass-rate windows, GRPO dead-group signal and model Jaccard distances")
    pp.add_argument("file", help="CSV (long or wide) or JSONL of evaluation results")
    pp.add_argument("--preset", choices=list(PRESETS.keys()), default="hle8")
    pp.add_argument("--model", help="Target rollout model (default: model with most attempts)")
    pp.add_argument("--min", type=float, help="Custom minimum pass rate")
    pp.add_argument("--max", type=float, help="Custom maximum pass rate")
    pp.add_argument("--format", choices=["text", "json", "csv"], default="text")
    pp.add_argument("--reject-csv", help="Export out-of-window task IDs + reasons to this CSV")
    pp.add_argument("--out")
    pp.set_defaults(func=cmd_passband)

    pt = sub.add_parser("trace", help="Audit agent trajectory provenance, pairing, signatures and token inflation")
    pt.add_argument("file", help="JSONL file with OpenAI/Anthropic messages or events")
    pt.add_argument("--turn-metric", choices=["tool_rounds", "user_turns"], default="tool_rounds")
    pt.add_argument("--min-turns", type=int)
    pt.add_argument("--min-tools", type=int)
    pt.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    pt.add_argument("--fail-on", action="store_true", help="Exit 1 if any trace fails")
    pt.add_argument("--out")
    pt.set_defaults(func=cmd_trace)

    pw = sub.add_parser("power", help="Paired McNemar significance and sample-size power calculator")
    pw.add_argument("--paired", help="CSV/JSONL with per-task model outcomes")
    pw.add_argument("--model-a", help="Model A name/column for paired comparison")
    pw.add_argument("--model-b", help="Model B name/column for paired comparison")
    pw.add_argument("--p", type=float, default=0.60, help="Baseline pass rate (planning mode)")
    pw.add_argument("--delta", type=float, default=0.02, help="True difference, e.g. 0.02 = 2pp")
    pw.add_argument("--rho", type=float, default=0.5, help="Paired outcome correlation (-0.99..0.99)")
    pw.add_argument("--n", type=int, default=200, help="Benchmark size")
    pw.add_argument("--alpha", type=float, default=0.05)
    pw.add_argument("--format", choices=["text", "json"], default="text")
    pw.add_argument("--out")
    pw.set_defaults(func=cmd_power)

    ptco = sub.add_parser("tco", help="Compute effective cost per accepted item and generate RFQ clauses")
    ptco.add_argument("--vendor", action="append", default=[], help="Repeatable k=v,... e.g. name=A,price=200,first_pass=0.9,final_yield=0.95,review_hours=0.2,qa_hourly=300")
    ptco.add_argument("--vendors-json", help="JSON file with {vendors:[...], target:N}")
    ptco.add_argument("--target", type=int)
    ptco.add_argument("--max-reworks", type=int, default=3)
    ptco.add_argument("--format", choices=["text", "json"], default="text")
    ptco.add_argument("--out")
    ptco.add_argument("--rfq-out", help="Also write RFQ acceptance clauses Markdown to file")
    ptco.add_argument("--pricing-unit", choices=["accepted", "delivered"], default="accepted")
    ptco.add_argument("--license-scope", choices=["non-exclusive", "exclusive", "buyout"], default="non-exclusive")
    ptco.add_argument("--sampling-pct", type=int, default=20)
    ptco.set_defaults(func=cmd_tco)

    pr = sub.add_parser("rules", help="List all package lint rules (supports --json and --lang zh)")
    pr.add_argument("--json", action="store_true")
    pr.add_argument("--lang", choices=["en", "zh"], default="en")
    pr.add_argument("--out")
    pr.set_defaults(func=cmd_rules)

    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
