"""Shared result types and report formatters (terminal / JSON / Markdown / SARIF)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class Finding:
    rule_id: str
    severity: str
    title: str
    message: str
    file: str = ""
    line: int = 0
    remediation: str = ""
    task: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v != "" and not (k == "line" and v == 0)}


@dataclass
class RuleSpec:
    rule_id: str
    category: str
    default_severity: str
    title_en: str
    title_zh: str
    why_en: str
    why_zh: str
    fix_en: str
    fix_zh: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def summarize(findings: list[Finding]) -> dict[str, int]:
    return {
        "error": sum(1 for f in findings if f.severity == Severity.ERROR.value),
        "warning": sum(1 for f in findings if f.severity == Severity.WARNING.value),
        "info": sum(1 for f in findings if f.severity == Severity.INFO.value),
        "total": len(findings),
    }


def to_json_report(tool: str, findings: list[Finding], meta: dict[str, Any] | None = None) -> str:
    payload = {
        "tool": tool,
        "brand": "DataRSI",
        "summary": summarize(findings),
        "passed": summarize(findings)["error"] == 0,
        "meta": meta or {},
        "findings": [f.to_dict() for f in findings],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def to_markdown_report(tool: str, findings: list[Finding], meta: dict[str, Any] | None = None) -> str:
    s = summarize(findings)
    lines = [
        f"# {tool} QA Report",
        "",
        f"- Brand: DataRSI",
        f"- Result: {'PASS' if s['error'] == 0 else 'FAIL'} ({s['error']} errors, {s['warning']} warnings, {s['info']} info)",
    ]
    if meta:
        for k, v in meta.items():
            lines.append(f"- {k}: {v}")
    lines += ["", "| Rule | Severity | Location | Finding | Remediation |", "|---|---|---|---|---|"]
    for f in findings:
        loc = f.file + (f":{f.line}" if f.line else "")
        if f.task:
            loc = f"{f.task} :: {loc}" if loc else f.task
        def esc(x: str) -> str:
            return x.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {f.rule_id} | {f.severity} | {esc(loc)} | {esc(f.title)}: {esc(f.message)} | {esc(f.remediation)} |")
    if not findings:
        lines.append("| — | — | — | No issues found | — |")
    return "\n".join(lines) + "\n"


def to_sarif(tool: str, findings: list[Finding], rules: list[RuleSpec], uri_base: str = "") -> str:
    """SARIF v2.1.0 for GitHub Code Scanning inline PR annotations."""
    level_map = {"error": "error", "warning": "warning", "info": "note"}
    rule_index = {r.rule_id: i for i, r in enumerate(rules)}
    results = []
    for f in findings:
        uri = f.file.replace("\\", "/")
        if uri_base and not uri.startswith(("http://", "https://")):
            uri = uri_base.rstrip("/") + "/" + uri
        region: dict[str, Any] = {"startLine": max(1, f.line)}
        loc: dict[str, Any] = {
            "physicalLocation": {
                "artifactLocation": {"uri": uri or "task.toml"},
                "region": region,
            }
        }
        results.append({
            "ruleId": f.rule_id,
            "ruleIndex": rule_index.get(f.rule_id, 0),
            "level": level_map.get(f.severity, "warning"),
            "message": {"text": f"{f.title}: {f.message}" + (f" Fix: {f.remediation}" if f.remediation else "")},
            "locations": [loc],
        })
    payload = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": tool,
                    "informationUri": "https://www.datamining.cloud/tools/",
                    "rules": [
                        {
                            "id": r.rule_id,
                            "name": r.title_en.replace(" ", ""),
                            "shortDescription": {"text": r.title_en},
                            "fullDescription": {"text": r.why_en},
                            "help": {"text": r.fix_en},
                            "defaultConfiguration": {"level": level_map.get(r.default_severity, "warning")},
                        }
                        for r in rules
                    ],
                }
            },
            "results": results,
        }],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def format_terminal(findings: list[Finding], color: bool = True) -> str:
    codes = {"error": "\033[31m", "warning": "\033[33m", "info": "\033[36m"}
    reset = "\033[0m" if color else ""
    badge = {"error": "FAIL", "warning": "WARN", "info": "INFO"}
    lines = []
    for f in findings:
        c = codes.get(f.severity, "") if color else ""
        loc = f"{f.task} :: " if f.task else ""
        loc += f.file + (f":{f.line}" if f.line else "")
        lines.append(f"{c}{badge.get(f.severity, 'WARN'):4}{reset}  {f.rule_id}  {loc}\n      {f.title} — {f.message}")
        if f.remediation:
            lines.append(f"      ↳ Fix: {f.remediation}")
    s = summarize(findings)
    lines.append("")
    lines.append(f"Summary: {s['error']} error(s), {s['warning']} warning(s), {s['info']} info — {'PASS' if s['error'] == 0 else 'FAIL'}")
    return "\n".join(lines)
