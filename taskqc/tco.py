"""Effective cost-per-accepted-task (TCO) model and RFQ acceptance-clause generator.

Pure functions `analyze_vendors` and `generate_rfq` mirrored 1:1 in JS.
"""
from __future__ import annotations

import math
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
    delivered_needed = int(math.ceil(target / final_yield - 1e-9))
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
    "preset_label_zh": "8 次独立采样答对 1–5 次（通过率 12.5%–62.5%）",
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


RFQ_TEXT_ZH = {
    "passband": ("难度通过率窗口", ""),
    "golden_nop": ("Golden / NOP 双向预检", "参考解放入环境须取得满分（1.0 / 100%），空操作（no-op）答卷须得 0 分，连续独立复跑 2 次结果一致。"),
    "determinism_3run": ("同答卷 3 连跑确定性", "同一份模型答卷连续判分 3 次，各分项得分与总分必须逐条完全一致。"),
    "anti_gaming": ("防投机与等价变体测试", "判分器必须通过预设“语法对但语义错”的蒙对样例测试，且不得误杀功能等价但写法不同的参考变体。"),
    "sha256": ("SHA-256 文件清单一致性", "交付全量文件清单与 SHA-256 哈希，最终打包后重新生成清单，零过期哈希、零缺失文件。"),
    "license_whitelist": ("开源许可证白名单", "代码与素材限 MIT、Apache-2.0、BSD、ISC 或完整自研原创；GPL/AGPL/LGPL 未经书面批准不得混入。"),
    "no_pr_leak": ("防污染与来源脱敏", "不得为公开题库改数字/换名称/翻译语言的近变体；公开交付清单不得含上游 PR 编号、PR 链接或 head commit SHA。"),
    "trace_provenance": ("轨迹来源真实性（适用时）", "轨迹须为原始代理抓包通信记录而非本地重构导出；模型 thinking 签名与加密推理字段按字节原样保留；失败轨迹保留标注不得删除。"),
    "network_isolation": ("沙箱网络与只读挂载隔离", "agent 运行默认 network_mode = no-network；验证阶段 tests/verifier 只读挂载，agent 不可写改。"),
    "heldout_rotation": ("私有留出轮换与保密", "排他私有留出集不得提供给其他客户用于评测或训练；建立季度轮换机制替换疑似泄露或已饱和题目。"),
}


def generate_rfq_zh(cfg: dict[str, Any]) -> str:
    pm = "仅按验收合格（ACCEPTED）条数计费；退修与最终拒收条数不计入交付量。" if cfg["pricing_unit"] == "accepted" else "按交付条数计费（买方承担报废风险，须另约定最低入库率 SLA）。"
    scope_map = {"non-exclusive": "非独家授权（供应商保留在非冲突范围复用权利，以合同授权书为准）", "exclusive": "行业/用途排他授权", "buyout": "买断（全部知识产权转让）"}
    lines = [
        "# 后训练数据 / RL 环境交付验收技术规格书（招标/合同附件模板）",
        "",
        "> 由 DataRSI taskqc 生成 — https://www.datamining.cloud/tools/tco/",
        "",
        "## 一、商务与验收口径",
        f"- **计费单位**：{pm}",
        f"- **最大退修次数**：{cfg['max_reworks']} 次——超过 {cfg['max_reworks']} 次退修仍未达标的条目直接拒收。",
        f"- **抽检比例**：按领域分层随机抽检不低于 {cfg['sampling_pct']}%（格式、哈希与文件清单实行 100% 机检）。",
        f"- **授权方式**：{scope_map.get(cfg['license_scope'], cfg['license_scope'])}，合同中须明确训练/评测使用权、下游衍生模型商用权与再分发限制。",
        "",
        "## 二、机器可验质量门",
    ]
    if cfg.get("passband"):
        lines.append(f"- [ ] **难度通过率窗口**：{cfg['preset_label_zh']}；供应商须随批提交自测试测台账（模型版本、推理档位、采样次数、预算口径与逐题通过次数）。")
    for key in ("golden_nop", "determinism_3run", "anti_gaming", "sha256", "license_whitelist", "no_pr_leak", "trace_provenance", "network_isolation", "heldout_rotation"):
        if cfg.get(key):
            title, body = RFQ_TEXT_ZH[key]
            lines.append(f"- [ ] **{title}**：{body}")
    lines += [
        "",
        "## 三、随批交付证据包（缺一不可）",
        "- [ ] `task.toml` 与题面文件（instruction.md）同判卷材料（tests/verifier、solution）目录隔离",
        "- [ ] 固定版本标签或摘要（非 latest）的 Dockerfile / 可复现环境镜像定义，及实测冷启动时长记录",
        "- [ ] 试测台账（CSV/JSONL）：模型 ID、harness 版本/commit、第几次尝试、单题得分、耗时秒数、token 用量、失败原因",
        "- [ ] 最终定稿后生成的 `SHA256SUMS`（可用 `taskqc check` 一键核验）",
        "- [ ] 历史无效/退修条目在台账中原样保留并标注状态（不得静默删除失败记录）",
        "",
        "*验收工具命令：`taskqc check ./交付目录 --format markdown --lang zh --fail-on error`*",
    ]
    return "\n".join(lines) + "\n"


def generate_rfq(opts: dict[str, Any] | None = None) -> str:
    cfg = {**DEFAULT_CLAUSES, **(opts or {})}
    if cfg.get("lang") == "zh":
        return generate_rfq_zh(cfg)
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
