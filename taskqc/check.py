"""Harbor / RL task-package linter (TC001–TC015).

Core entry point is `check_files(files, hashes)`, a pure function over a virtual
filesystem mapping `relative_path -> text_content` and `relative_path -> sha256_hex`.
It has zero I/O and a 1:1 JavaScript port so CLI and browser checks agree bit-for-bit.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tomllib
import zipfile
from pathlib import Path

from .models import Finding, RuleSpec, Severity

RULES: list[RuleSpec] = [
    RuleSpec("TC001", "packaging", "error", "Missing instruction file",
             "缺少题面文件",
             "The model-facing instruction (instruction.md or task.md) is required for Harbor-style task packages.",
             "Harbor 题包必须有模型可见的 instruction.md 或 task.md。",
             "Add instruction.md (or task.md) at the task root.", "在题包根目录补齐 instruction.md（或 task.md）。"),
    RuleSpec("TC002", "packaging", "error", "Missing or invalid task.toml",
             "task.toml 缺失或解析失败",
             "task.toml defines agent/verifier timeouts, network modes and environment spec. Invalid TOML breaks Harbor runners.",
             "task.toml 定义超时、网络模式和环境规格，缺失或语法错误会让 Harbor 无法启动。",
             "Fix task.toml syntax and include [agent], [verifier], [environment] sections.", "修正 TOML 语法并补齐 [agent]、[verifier]、[environment] 段。"),
    RuleSpec("TC003", "packaging", "error", "Missing verifier or test suite",
             "缺少判分器或测试套件",
             "Packages without automated tests or verifiers force manual grading and cannot run Golden/NOP prechecks.",
             "没有自动测试/验证脚本就只能人工打分，也无法跑 Golden/NOP 预检。",
             "Include tests/ or a verifier script outside solution/.", "提供 tests/ 目录或独立的 verifier 脚本。"),
    RuleSpec("TC004", "packaging", "warning", "Missing Dockerfile",
             "缺少 Dockerfile 环境定义",
             "Without a committed Dockerfile, environment rebuilds depend on host state and fail cross-machine reproducibility.",
             "没有 Dockerfile，环境依赖宿主机状态，跨机器复跑容易漂移。",
             "Add environment/Dockerfile (or Dockerfile) with pinned base images.", "补充 environment/Dockerfile 并固定基础镜像版本。"),
    RuleSpec("TC005", "leakage", "error", "Upstream PR / commit leakage",
             "上游 PR 号或 head commit 泄露",
             "Public PR numbers, pull URLs or head commit SHAs let anyone fetch the golden patch from upstream GitHub, silently contaminating public evaluation results.",
             "公开 PR 号、pull 链接或 head commit SHA 能让人直接拉到上游补丁，公开评测会被污染。",
             "Remove pull_request, pull/* URLs and head_commit_hash/head_sha from public bundles.", "从公开题包中删除 pull_request、PR 链接和 head_commit_hash/head_sha。"),
    RuleSpec("TC006", "leakage", "error", "Instruction leaks grading internals",
             "题面泄露评分细则或验证器内部路径",
             "Exposing rubric weights, point deductions, verifier paths or solution script paths in the instruction invites gaming instead of solving.",
             "题面暴露分值权重、扣分规则、验证器路径或参考脚本路径，模型容易对着分值投机。",
             "Keep rubric weights, verifier internals and solution paths out of instruction.md.", "把分值权重、验证器细节和参考脚本路径移出 instruction.md。"),
    RuleSpec("TC007", "reward_hacking", "error", "Solution or tests baked into agent image",
             "参考答案或测试被打进 agent 镜像",
             "Dockerfile COPY of solution/ or tests/, or world-writable test directories, enables trivial reward hacking.",
             "Dockerfile 把 solution 或 tests 复制进镜像、或测试目录全局可写，模型可直接改测试或抄答案。",
             "Keep solution out of agent image; mount tests read-only only at verification time.", "参考答案不要进 agent 镜像；测试仅在验证阶段只读挂载。"),
    RuleSpec("TC008", "security", "warning", "Public network access enabled",
             "网络未隔离（public）",
             "Public network access during agent runs allows looking up benchmark answers online unless explicitly required by the task.",
             "agent 运行阶段开放公网可能直接搜到公开答案，除非任务本身明确要求联网。",
             "Set [agent] network_mode = \"no-network\" unless live network is part of the task spec.", "非联网任务将 [agent] network_mode 设为 \"no-network\"。"),
    RuleSpec("TC009", "reward_hacking", "error", "Verifier trusts untrusted state or self-report",
             "判分器信任不可信状态或自报结果",
             "Verifier code that eval()s raw answers, reads a self-reported 'passed' flag without re-running, or chmods tests 777 can be fooled by non-solutions.",
             "判分脚本 eval 原始答案、只读自报 passed 字段、或 chmod 777 测试目录，都可能被判分作弊绕过。",
             "Re-derive ground truth, execute real tests, and never eval untrusted output or mark tests writable.", "重新推导标准答案、真实执行测试，禁止 eval 不可信输入或放开测试写权限。"),
    RuleSpec("TC010", "integrity", "error", "SHA256 manifest mismatch",
             "SHA256 清单与文件不一致",
             "Stale SHA256SUMS / manifest hashes are an automatic line-by-line acceptance rejection (even a single mismatched entry fails the batch).",
             "SHA256SUMS 或 manifest 哈希过期，是验收逐行核对时最常见的整批打回原因之一。",
             "Regenerate SHA256SUMS after the final file edit and verify all listed files exist.", "最后一次改文件后重新生成 SHA256SUMS，并核对清单内文件都存在。"),
    RuleSpec("TC011", "compliance", "warning", "Copyleft or restricted license detected",
             "检出 GPL/AGPL 等受限许可证",
             "GPL/AGPL/LGPL copyleft licenses are rejected by default in many commercial training-data procurements.",
             "GPL/AGPL/LGPL 等强传染许可证在许多商业训练数据采购白名单之外。",
             "Replace GPL/AGPL code with MIT/Apache-2.0/BSD sources or obtain explicit written buyer approval.", "替换为 MIT/Apache-2.0/BSD 代码，或事先取得买方书面许可。"),
    RuleSpec("TC012", "difficulty", "warning", "Difficulty not calibrated",
             "难度未标定或标记为待验证",
             "Missing difficulty metadata or 'candidate-unverified' means supplier passband self-test evidence is not recorded in the manifest.",
             "difficulty 缺失或仍是 candidate-unverified，说明交付方自测通过率证据尚未写入清单。",
             "Run model calibration (e.g. 8 attempts) and record difficulty band plus measured pass rate.", "完成模型试测（如 8 次采样）并在清单中写入难度档位与实测通过率。"),
    RuleSpec("TC013", "runtime", "warning", "Agent timeout missing or risky",
             "agent 超时缺失或过紧",
             "Missing agent timeout_sec or values below 60s frequently cause flaky aborts on slow tool calls.",
             "缺少 agent timeout_sec 或小于 60 秒，容易在工具调用稍慢时整批中止。",
             "Set realistic [agent] timeout_sec measured on target hardware, not guessed.", "按目标机器实测设置合理的 [agent] timeout_sec，不要填估算值。"),
    RuleSpec("TC014", "runtime", "warning", "Floating Docker base image tag",
             "基础镜像使用浮动 latest 标签",
             "FROM *:latest makes builds non-reproducible as upstream images change silently.",
             "基础镜像用 latest 标签会随后续上游更新静默变化，破坏环境可复现性。",
             "Pin a specific version tag (and ideally @sha256 digest).", "固定具体版本标签（最好附带 @sha256 摘要）。"),
    RuleSpec("TC015", "packaging", "info", "Golden solution missing",
             "缺少参考解（无法自动验 Golden=1）",
             "Without solution/ or a reference solver script, buyers cannot automatically run the Golden=1 precheck before rollout.",
             "没有 solution/ 参考解，买方无法在跑模型前自动验证 Golden=1。",
             "Provide solution/solve.sh or a documented golden patch/script.", "提供 solution/solve.sh 或清晰的参考补丁/脚本。"),
]

TEXT_EXTS = {
    ".md", ".txt", ".toml", ".py", ".sh", ".yaml", ".yml", ".json", ".jsonl",
    ".dockerfile", ".cfg", ".ini", ".c", ".h", ".cpp", ".rs", ".js", ".ts", ".go", ".java",
}

PR_RE = re.compile(r"github\.com/[^\s)]+/pull/\d+|\bpull_request\s*=|pr_number\s*=", re.IGNORECASE)
SHA_FIELD_RE = re.compile(r'(head_commit_hash|head_sha)\s*=\s*["\']?[0-9a-fA-F]{7,40}', re.IGNORECASE)
INSTR_INTERNAL_RE = re.compile(
    r"(/tests?/|test_outputs?\.py|solution\.(sh|py)|solve\.sh|\+\s*\d+\s*(?:分|points?|pts)|-\s*\d+\s*(?:分|points?|pts)|weight\s*=|扣分)",
    re.IGNORECASE,
)
DOCKER_COPY_SOL_RE = re.compile(r"^\s*(?:COPY|ADD)\s+.*(?:solution|golden|tests?)(?:\s|$)", re.IGNORECASE | re.MULTILINE)
DOCKER_COPY_ALL_RE = re.compile(r"^\s*(?:COPY|ADD)\s+\.\s+(?:/app|/workspace|/work)(?:/\s*)?\s*$", re.IGNORECASE | re.MULTILINE)
CHMOD_777_RE = re.compile(r"chmod\s+(?:-R\s+)?777\b", re.IGNORECASE)
EVAL_RE = re.compile(r"\beval\s*\(|\bexec\s*\(", re.IGNORECASE)
GPL_RE = re.compile(r"\bAGPL-?\d?(?:\.\d)?\b|\bGPL-?3(?:\.0)?\b|\bGNU GENERAL PUBLIC LICENSE\b|\bLGPL-?\d?(?:\.\d)?\b", re.IGNORECASE)


def sha256_hex(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _find_key(files: dict[str, str], names: list[str]) -> str | None:
    lower = {k.lower(): k for k in files}
    for n in names:
        if n.lower() in lower:
            return lower[n.lower()]
    return None


def _parse_sha_manifest(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", s)
        if m:
            out[m.group(2).strip().lstrip("./")] = m.group(1).lower()
    return out


def check_files(files: dict[str, str], hashes: dict[str, str] | None = None) -> list[Finding]:
    """Lint a single task package represented as relative-path -> text dict.

    `hashes` may supply precomputed SHA-256 of file bytes; otherwise hashes are
    computed from the UTF-8 text. Binary files are best passed via `hashes` only
    (omit them from `files` so text regexes never run on binary data).
    """
    if hashes is None:
        hashes = {p: sha256_hex(c) for p, c in files.items()}

    findings: list[Finding] = []

    def add(rule_id: str, sev: Severity | None, message: str, file: str = "", line: int = 0, remediation: str = ""):
        spec = next(r for r in RULES if r.rule_id == rule_id)
        findings.append(Finding(
            rule_id=rule_id,
            severity=sev.value if sev else spec.default_severity,
            title=spec.title_en,
            message=message,
            file=file,
            line=line,
            remediation=remediation or spec.fix_en,
        ))

    # TC001 instruction
    instr_key = _find_key(files, ["instruction.md", "task.md", "instruction.txt"])
    instruction = files.get(instr_key, "") if instr_key else ""
    if not instr_key:
        add("TC001", Severity.ERROR, "Neither instruction.md nor task.md found in task root.")

    # TC002 task.toml
    toml_key = _find_key(files, ["task.toml"])
    toml_text = files.get(toml_key, "") if toml_key else ""
    toml_data: dict = {}
    if not toml_key:
        add("TC002", Severity.ERROR, "task.toml is missing.", "task.toml")
    else:
        try:
            toml_data = tomllib.loads(toml_text)
        except Exception as e:
            add("TC002", Severity.ERROR, f"task.toml failed to parse: {e}", toml_key)

    agent_cfg = toml_data.get("agent", {}) if isinstance(toml_data.get("agent"), dict) else {}
    env_cfg = toml_data.get("environment", {}) if isinstance(toml_data.get("environment"), dict) else {}
    verifier_cfg = toml_data.get("verifier", {}) if isinstance(toml_data.get("verifier"), dict) else {}
    meta_cfg = toml_data.get("metadata", {}) if isinstance(toml_data.get("metadata"), dict) else {}

    # TC003 tests / verifier
    test_files = [p for p in files if p.lower().startswith("tests/") or re.match(r"(^|/)(verify|grader|test_)[^/]*\.py$", p.lower())]
    test_files = [p for p in test_files if not p.lower().startswith("solution/")]
    if not test_files:
        add("TC003", Severity.ERROR, "No tests/ directory or verify*/test_*.py script found.")

    # TC004 Dockerfile
    docker_keys = [p for p in files if p == "Dockerfile" or p.lower() == "environment/dockerfile" or p.endswith(".Dockerfile") or p.lower().endswith("/dockerfile")]
    docker_text = "\n".join(files[p] for p in docker_keys)
    if not docker_keys:
        add("TC004", Severity.WARNING, "No Dockerfile or environment/Dockerfile found.")

    # TC005 PR / commit leakage in manifest or instruction
    for path, content in [(toml_key, toml_text), (instr_key, instruction)]:
        if not path or not content:
            continue
        for idx, line in enumerate(content.splitlines(), start=1):
            if PR_RE.search(line) or SHA_FIELD_RE.search(line):
                add("TC005", Severity.ERROR, "Upstream PR reference or head commit SHA exposed — can reverse-engineer golden patch on public repos.", path, idx)
                break
    # also scan metadata json files for head SHA
    for p, content in files.items():
        if p.lower().endswith(".json") and not p.lower().startswith("tests/"):
            if re.search(r'"(?:head_commit_hash|head_sha)"\s*:\s*"[0-9a-fA-F]{7,40}"', content):
                add("TC005", Severity.ERROR, "JSON manifest contains head_commit_hash/head_sha which maps directly to a public PR commit.", p)

    # TC006 instruction leaks rubric weights / verifier paths
    if instruction:
        for idx, line in enumerate(instruction.splitlines(), start=1):
            if INSTR_INTERNAL_RE.search(line):
                add("TC006", Severity.ERROR, f"Instruction references grading internals, solution path, or point values: {line.strip()[:90]}", instr_key or "instruction.md", idx)
                break

    # TC007 solution/tests baked into image or world-writable
    if docker_text:
        if DOCKER_COPY_SOL_RE.search(docker_text) or DOCKER_COPY_ALL_RE.search(docker_text):
            add("TC007", Severity.ERROR, "Dockerfile copies solution/tests (or entire build context) into the image visible to the agent.", docker_keys[0])
        for idx, line in enumerate(docker_text.splitlines(), start=1):
            if CHMOD_777_RE.search(line) and re.search(r"test|solution|verify", line, re.IGNORECASE):
                add("TC007", Severity.ERROR, "Dockerfile makes test/solution paths world-writable (chmod 777).", docker_keys[0], idx)
                break
        # unpinned latest base image (TC014)
        for idx, line in enumerate(docker_text.splitlines(), start=1):
            m = re.match(r"^\s*FROM\s+(\S+)", line, re.IGNORECASE)
            if m and (m.group(1).endswith(":latest") or (":" not in m.group(1) and "@" not in m.group(1))):
                add("TC014", Severity.WARNING, f"Base image '{m.group(1)}' is unpinned or uses :latest.", docker_keys[0], idx)
                break

    # TC008 network modes
    agent_net = str(agent_cfg.get("network_mode", "")).lower()
    env_net = str(env_cfg.get("network_mode", "")).lower()
    if agent_net == "public":
        add("TC008", Severity.WARNING, "[agent] network_mode is 'public' — agent can search online unless task explicitly requires it.", toml_key or "task.toml")
    elif not agent_net and not toml_data.get("network_mode"):
        # top-level or agent network_mode unset; env public also risky
        if env_net == "public" or toml_data:
            add("TC008", Severity.WARNING, "Agent network_mode is not explicitly set to no-network (or environment network is public).", toml_key or "task.toml")
    if env_net == "public" and agent_net == "no-network":
        add("TC008", Severity.INFO, "[environment] network_mode is 'public' while agent is no-network — verify build-time downloads do not fetch benchmark answers.", toml_key or "task.toml")

    # TC009 verifier red flags (skip good re-derivation patterns, flag real anti-patterns)
    for p in test_files:
        c = files[p]
        if EVAL_RE.search(c):
            add("TC009", Severity.ERROR, "Verifier calls eval()/exec() on candidate-controlled content.", p)
        if re.search(r'\["passed"\]|\[\'passed\'\]|get\(["\']passed["\']', c) and "subprocess" not in c and "run(" not in c:
            add("TC009", Severity.ERROR, "Verifier trusts a self-reported 'passed' field without executing tests.", p)

    # TC010 SHA256 manifest consistency
    sha_keys = [p for p in files if p.lower() in ("sha256sums", "sha256sums.txt") or p.lower().endswith("/sha256sums")]
    listed: set[str] = set()
    for sk in sha_keys:
        entries = _parse_sha_manifest(files[sk])
        for rel, expected in entries.items():
            listed.add(rel)
            if rel not in hashes:
                add("TC010", Severity.ERROR, f"Manifest lists '{rel}' but that file is missing.", sk)
            elif hashes[rel] != expected:
                add("TC010", Severity.ERROR, f"SHA-256 mismatch for '{rel}' (stale manifest after file edit).", sk)
    # JSON manifest with sha256 map support
    for p in files:
        if p.lower() in ("manifest.json", "file-manifest.json"):
            try:
                j = json.loads(files[p])
                fmap = j.get("files") if isinstance(j, dict) else None
                if isinstance(fmap, dict):
                    for rel, expected in fmap.items():
                        listed.add(rel)
                        if rel not in hashes:
                            add("TC010", Severity.ERROR, f"manifest.json lists '{rel}' which is missing.", p)
                        elif isinstance(expected, str) and re.fullmatch(r"[0-9a-fA-F]{64}", expected) and hashes[rel] != expected.lower():
                            add("TC010", Severity.ERROR, f"manifest.json hash mismatch for '{rel}'.", p)
            except Exception:
                pass

    # TC011 GPL / AGPL / LGPL license headers
    for p, content in files.items():
        base = p.lower().split("/")[-1]
        if base.startswith("license") or base.startswith("copying") or p.lower().endswith((".py", ".sh", ".c", ".rs")):
            if GPL_RE.search(content):
                add("TC011", Severity.WARNING, f"GPL/AGPL/LGPL license marker found in {base} — outside default commercial whitelist (MIT/Apache-2.0/BSD).", p)

    # TC012 difficulty calibration
    diff = str(meta_cfg.get("difficulty", "")).strip().lower()
    if not diff or diff in ("candidate-unverified", "unverified", "unknown", "todo", "tbd"):
        add("TC012", Severity.WARNING, f"metadata.difficulty is '{diff or 'missing'}' — attach supplier self-test passband evidence before delivery.", toml_key or "task.toml")

    # TC013 agent timeout
    t_out = agent_cfg.get("timeout_sec")
    if t_out is None or not isinstance(t_out, (int, float)) or t_out < 60:
        add("TC013", Severity.WARNING, f"[agent] timeout_sec is {t_out!r} — missing or too tight for stable rollouts.", toml_key or "task.toml")

    # TC015 golden solution
    sol_files = [p for p in files if p.lower().startswith("solution/") or p.lower() in ("solution.sh", "solve.sh")]
    if not sol_files:
        add("TC015", Severity.INFO, "No solution/ or reference solver found — Golden=1 precheck must be run manually.")

    return findings


def read_task_dir(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Read one task directory into (text_files, all_file_hashes)."""
    text_files: dict[str, str] = {}
    hashes: dict[str, str] = {}
    root = root.resolve()
    for p in sorted(root.rglob("*")):
        if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(root).as_posix()
        raw = p.read_bytes()
        hashes[rel] = hashlib.sha256(raw).hexdigest()
        ext = p.suffix.lower()
        if ext in TEXT_EXTS or p.name.lower() in ("dockerfile", "sha256sums", "sha256sums.txt", "license"):
            try:
                text_files[rel] = raw.decode("utf-8")
            except UnicodeDecodeError:
                pass
    return text_files, hashes


def read_task_zip(zip_bytes: bytes) -> tuple[dict[str, str], dict[str, str], str]:
    """Read a single-task zip; strips a single shared top-level folder prefix."""
    raw_map: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir() or "__MACOSX" in info.filename:
                continue
            norm = info.filename.replace("\\", "/").lstrip("/")
            if any(part == ".." for part in norm.split("/")):
                continue
            raw_map[norm] = zf.read(info)
    if not raw_map:
        return {}, {}, ""
    tops = {k.split("/")[0] for k in raw_map if "/" in k}
    prefix = ""
    if len(tops) == 1 and all("/" in k for k in raw_map):
        prefix = next(iter(tops)) + "/"
    files: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for k, b in raw_map.items():
        rel = k[len(prefix):] if k.startswith(prefix) else k
        hashes[rel] = hashlib.sha256(b).hexdigest()
        p = Path(rel)
        if p.suffix.lower() in TEXT_EXTS or p.name.lower() in ("dockerfile", "sha256sums", "sha256sums.txt", "license"):
            try:
                files[rel] = b.decode("utf-8")
            except UnicodeDecodeError:
                pass
    return files, hashes, prefix


def discover_task_roots(root: Path) -> list[Path]:
    """Find task roots (directories directly containing task.toml) under a directory."""
    roots = []
    for p in sorted(root.rglob("task.toml")):
        if ".git" not in p.parts:
            roots.append(p.parent)
    return roots
