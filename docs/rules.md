# Rule reference (`taskqc check`)

Generated from `taskqc/check.py`. All rules run locally with zero network access.

| ID | Severity | Category | 英文规则名 | 中文规则名 |
|---|---|---|---|---|
| `TC001` | error | packaging | Missing instruction file | 缺少题面文件 |
| `TC002` | error | packaging | Missing or invalid task.toml | task.toml 缺失或解析失败 |
| `TC003` | error | packaging | Missing verifier or test suite | 缺少判分器或测试套件 |
| `TC004` | warning | packaging | Missing Dockerfile | 缺少 Dockerfile 环境定义 |
| `TC005` | error | leakage | Upstream PR / commit leakage | 上游 PR 号或 head commit 泄露 |
| `TC006` | error | leakage | Instruction leaks grading internals | 题面泄露评分细则或验证器内部路径 |
| `TC007` | error | reward_hacking | Solution or tests baked into agent image | 参考答案或测试被打进 agent 镜像 |
| `TC008` | warning | security | Public network access enabled | 网络未隔离（public） |
| `TC009` | error | reward_hacking | Verifier trusts untrusted state or self-report | 判分器信任不可信状态或自报结果 |
| `TC010` | error | integrity | SHA256 manifest mismatch | SHA256 清单与文件不一致 |
| `TC011` | warning | compliance | Copyleft or restricted license detected | 检出 GPL/AGPL 等受限许可证 |
| `TC012` | warning | difficulty | Difficulty not calibrated | 难度未标定或标记为待验证 |
| `TC013` | warning | runtime | Agent timeout missing or risky | agent 超时缺失或过紧 |
| `TC014` | warning | runtime | Floating Docker base image tag | 基础镜像使用浮动 latest 标签 |
| `TC015` | info | packaging | Golden solution missing | 缺少参考解（无法自动验 Golden=1） |

## Details / 详细说明

### TC001 — 缺少题面文件 / Missing instruction file

- Severity: `error` | Category: `packaging`
- Why (EN): The model-facing instruction (instruction.md or task.md) is required for Harbor-style task packages.
- 原因（中文）: Harbor 题包必须有模型可见的 instruction.md 或 task.md。
- Fix (EN): Add instruction.md (or task.md) at the task root.
- 修复建议（中文）: 在题包根目录补齐 instruction.md（或 task.md）。

### TC002 — task.toml 缺失或解析失败 / Missing or invalid task.toml

- Severity: `error` | Category: `packaging`
- Why (EN): task.toml defines agent/verifier timeouts, network modes and environment spec. Invalid TOML breaks Harbor runners.
- 原因（中文）: task.toml 定义超时、网络模式和环境规格，缺失或语法错误会让 Harbor 无法启动。
- Fix (EN): Fix task.toml syntax and include [agent], [verifier], [environment] sections.
- 修复建议（中文）: 修正 TOML 语法并补齐 [agent]、[verifier]、[environment] 段。

### TC003 — 缺少判分器或测试套件 / Missing verifier or test suite

- Severity: `error` | Category: `packaging`
- Why (EN): Packages without automated tests or verifiers force manual grading and cannot run Golden/NOP prechecks.
- 原因（中文）: 没有自动测试/验证脚本就只能人工打分，也无法跑 Golden/NOP 预检。
- Fix (EN): Include tests/ or a verifier script outside solution/.
- 修复建议（中文）: 提供 tests/ 目录或独立的 verifier 脚本。

### TC004 — 缺少 Dockerfile 环境定义 / Missing Dockerfile

- Severity: `warning` | Category: `packaging`
- Why (EN): Without a committed Dockerfile, environment rebuilds depend on host state and fail cross-machine reproducibility.
- 原因（中文）: 没有 Dockerfile，环境依赖宿主机状态，跨机器复跑容易漂移。
- Fix (EN): Add environment/Dockerfile (or Dockerfile) with pinned base images.
- 修复建议（中文）: 补充 environment/Dockerfile 并固定基础镜像版本。

### TC005 — 上游 PR 号或 head commit 泄露 / Upstream PR / commit leakage

- Severity: `error` | Category: `leakage`
- Why (EN): Public PR numbers, pull URLs or head commit SHAs let anyone fetch the golden patch from upstream GitHub, silently contaminating public evaluation results.
- 原因（中文）: 公开 PR 号、pull 链接或 head commit SHA 能让人直接拉到上游补丁，公开评测会被污染。
- Fix (EN): Remove pull_request, pull/* URLs and head_commit_hash/head_sha from public bundles.
- 修复建议（中文）: 从公开题包中删除 pull_request、PR 链接和 head_commit_hash/head_sha。

### TC006 — 题面泄露评分细则或验证器内部路径 / Instruction leaks grading internals

- Severity: `error` | Category: `leakage`
- Why (EN): Exposing rubric weights, point deductions, verifier paths or solution script paths in the instruction invites gaming instead of solving.
- 原因（中文）: 题面暴露分值权重、扣分规则、验证器路径或参考脚本路径，模型容易对着分值投机。
- Fix (EN): Keep rubric weights, verifier internals and solution paths out of instruction.md.
- 修复建议（中文）: 把分值权重、验证器细节和参考脚本路径移出 instruction.md。

### TC007 — 参考答案或测试被打进 agent 镜像 / Solution or tests baked into agent image

- Severity: `error` | Category: `reward_hacking`
- Why (EN): Dockerfile COPY of solution/ or tests/, or world-writable test directories, enables trivial reward hacking.
- 原因（中文）: Dockerfile 把 solution 或 tests 复制进镜像、或测试目录全局可写，模型可直接改测试或抄答案。
- Fix (EN): Keep solution out of agent image; mount tests read-only only at verification time.
- 修复建议（中文）: 参考答案不要进 agent 镜像；测试仅在验证阶段只读挂载。

### TC008 — 网络未隔离（public） / Public network access enabled

- Severity: `warning` | Category: `security`
- Why (EN): Public network access during agent runs allows looking up benchmark answers online unless explicitly required by the task.
- 原因（中文）: agent 运行阶段开放公网可能直接搜到公开答案，除非任务本身明确要求联网。
- Fix (EN): Set [agent] network_mode = "no-network" unless live network is part of the task spec.
- 修复建议（中文）: 非联网任务将 [agent] network_mode 设为 "no-network"。

### TC009 — 判分器信任不可信状态或自报结果 / Verifier trusts untrusted state or self-report

- Severity: `error` | Category: `reward_hacking`
- Why (EN): Verifier code that eval()s raw answers, reads a self-reported 'passed' flag without re-running, or chmods tests 777 can be fooled by non-solutions.
- 原因（中文）: 判分脚本 eval 原始答案、只读自报 passed 字段、或 chmod 777 测试目录，都可能被判分作弊绕过。
- Fix (EN): Re-derive ground truth, execute real tests, and never eval untrusted output or mark tests writable.
- 修复建议（中文）: 重新推导标准答案、真实执行测试，禁止 eval 不可信输入或放开测试写权限。

### TC010 — SHA256 清单与文件不一致 / SHA256 manifest mismatch

- Severity: `error` | Category: `integrity`
- Why (EN): Stale SHA256SUMS / manifest hashes are an automatic line-by-line acceptance rejection (even a single mismatched entry fails the batch).
- 原因（中文）: SHA256SUMS 或 manifest 哈希过期，是验收逐行核对时最常见的整批打回原因之一。
- Fix (EN): Regenerate SHA256SUMS after the final file edit and verify all listed files exist.
- 修复建议（中文）: 最后一次改文件后重新生成 SHA256SUMS，并核对清单内文件都存在。

### TC011 — 检出 GPL/AGPL 等受限许可证 / Copyleft or restricted license detected

- Severity: `warning` | Category: `compliance`
- Why (EN): GPL/AGPL/LGPL copyleft licenses are rejected by default in many commercial training-data procurements.
- 原因（中文）: GPL/AGPL/LGPL 等强传染许可证在许多商业训练数据采购白名单之外。
- Fix (EN): Replace GPL/AGPL code with MIT/Apache-2.0/BSD sources or obtain explicit written buyer approval.
- 修复建议（中文）: 替换为 MIT/Apache-2.0/BSD 代码，或事先取得买方书面许可。

### TC012 — 难度未标定或标记为待验证 / Difficulty not calibrated

- Severity: `warning` | Category: `difficulty`
- Why (EN): Missing difficulty metadata or 'candidate-unverified' means supplier passband self-test evidence is not recorded in the manifest.
- 原因（中文）: difficulty 缺失或仍是 candidate-unverified，说明交付方自测通过率证据尚未写入清单。
- Fix (EN): Run model calibration (e.g. 8 attempts) and record difficulty band plus measured pass rate.
- 修复建议（中文）: 完成模型试测（如 8 次采样）并在清单中写入难度档位与实测通过率。

### TC013 — agent 超时缺失或过紧 / Agent timeout missing or risky

- Severity: `warning` | Category: `runtime`
- Why (EN): Missing agent timeout_sec or values below 60s frequently cause flaky aborts on slow tool calls.
- 原因（中文）: 缺少 agent timeout_sec 或小于 60 秒，容易在工具调用稍慢时整批中止。
- Fix (EN): Set realistic [agent] timeout_sec measured on target hardware, not guessed.
- 修复建议（中文）: 按目标机器实测设置合理的 [agent] timeout_sec，不要填估算值。

### TC014 — 基础镜像使用浮动 latest 标签 / Floating Docker base image tag

- Severity: `warning` | Category: `runtime`
- Why (EN): FROM *:latest makes builds non-reproducible as upstream images change silently.
- 原因（中文）: 基础镜像用 latest 标签会随后续上游更新静默变化，破坏环境可复现性。
- Fix (EN): Pin a specific version tag (and ideally @sha256 digest).
- 修复建议（中文）: 固定具体版本标签（最好附带 @sha256 摘要）。

### TC015 — 缺少参考解（无法自动验 Golden=1） / Golden solution missing

- Severity: `info` | Category: `packaging`
- Why (EN): Without solution/ or a reference solver script, buyers cannot automatically run the Golden=1 precheck before rollout.
- 原因（中文）: 没有 solution/ 参考解，买方无法在跑模型前自动验证 Golden=1。
- Fix (EN): Provide solution/solve.sh or a documented golden patch/script.
- 修复建议（中文）: 提供 solution/solve.sh 或清晰的参考补丁/脚本。
