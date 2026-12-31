# taskqc（中文说明）

> 后训练数据与 RL 环境的**验收体检工具箱** —— 由 **[DataRSI](https://www.datamining.cloud)** 开源维护。
>
> 把题包泄露、评分器可被钻空子、通过率不在窗口、轨迹合成嫌疑与“把噪声当提升”这六类验收高频打回原因，变成可以写进 CI 的自动检查。

[English README](README.md) · [在线网页版（免安装）](https://www.datamining.cloud/tools/) · [规则手册](docs/rules.md)


### 在线网页版直达（纯浏览器本地计算，文件不上传服务器）

| 工具 | 直达链接 |
| --- | --- |
| 题包体检（TC001–TC015） | https://www.datamining.cloud/tools/package-check/ |
| 通过率窗口与 GRPO 信号筛选 | https://www.datamining.cloud/tools/passband/ |
| Agent 轨迹真实性审计 | https://www.datamining.cloud/tools/trace-audit/ |
| 分差显著性与样本量计算 | https://www.datamining.cloud/tools/significance/ |
| 有效入库单价（TCO）与验收规格书生成 | https://www.datamining.cloud/tools/tco/ |

---

## 为什么做这套工具

我们在一线交付后训练题包、RL 环境和轨迹数据时，发现买方验收标准正在迅速趋同：

1. **算法/RL 团队怕“零梯度废题”**：GRPO 同一道题采样 k 条，全对或全错时组内 advantage=0，不贡献梯度纯白烧卡。所以采样通过率必须卡在窗口内（如 8 次对 1–5 次、整体 <70%、avg@k<0.7），同时模型之间要有区分度（Jaccard 距离矩阵）。
2. **Eval 团队怕“判分漂移与假涨点”**：同答卷跑 3 次分数不一致、Golden 不得满分 / NOP 不为 0、测试能被 agent 改、或者 100 道题单跑高 1.5 分就被当成“显著提升”（实际 2pp 优势在常见相关度下需要约 4500 题才有 80% 把握测出来）。
3. **采购与商务怕“隐性验收成本”与“合规雷”**：报价单每题便宜一半，但首轮通过率 45%、最终入库率 60%，还要己方算法反复陪验 3 轮——算进内部 QA 人力后，**真实有效单价**反而比贵的供应商贵两倍多；SHA256 清单过期一项、GPL/AGPL 混进来、上游 PR 号或 `head_commit_hash` 没删干净，都是整批退回甚至泄露风险。
4. **收轨迹的团队怕“合成洗白”和“按 token 灌水”**：工具调用和返回对不上、用户消息全是 `"Please continue."` 自动续跑、`thinking.signature` 被抹成 `"..."`、长轨迹零报错过度干净、base64 大段填充、同一轨迹换包装重复卖。

## 30 秒上手

```bash
pip install -e .          # 在仓库根目录，纯标准库，零第三方依赖
taskqc rules --lang zh    # 查看全部规则

# 任务包体检（支持目录、批量目录或 .zip）
taskqc check examples/bad-task --lang zh
taskqc check examples/bad-task --format sarif --out taskqc.sarif

# 通过率窗口与 RL 有效信号（可一键导出拒收题目 CSV）
taskqc passband examples/eval-code5x5.csv --preset code25 --reject-csv rejected.csv
taskqc passband examples/eval-rollouts-long.csv --preset hle8

# 轨迹真实性审计
taskqc trace examples/traces.jsonl --format markdown

# 分差显著性与样本量计算
taskqc power --paired examples/eval-results-wide.csv --model-a Kimi-K3 --model-b GLM-5.2
taskqc power --p 0.62 --delta 0.02 --rho 0.5 --n 200

# 有效可入库单价与 RFQ 验收附件
taskqc tco --vendor "name=低价商A,price=120,first_pass=0.45,final_yield=0.6,review_hours=0.35,qa_hourly=300" --vendor "name=自测商B,price=200,first_pass=0.9,final_yield=0.96,review_hours=0.15,qa_hourly=300" --target 1000 --rfq-out rfq.md
```

也可以打开网页版直接用（纯前端本地计算，文件不上传任何服务器）：
`https://www.datamining.cloud/tools/`

## 子命令对照

| 子命令 | 面向角色 | 核心能力 |
|---|---|---|
| `taskqc check` | Harness / 数据工程 / 交付质检 | `TC001`–`TC015`：缺题面/清单/验证器/Dockerfile、上游 PR 与 head commit 泄露、题面泄露分值权重与判卷路径、solution/tests 打进镜像、chmod 777、公网开放、eval/自报 passed 判分、SHA256 不一致或缺文件、GPL/AGPL、难度未标定、超时过紧、`:latest` 浮动镜像。支持 SARIF 供 GitHub Code Scanning 在 PR 内联报错。 |
| `taskqc passband` | RL 算法 / Eval 团队 | 5 套验收通过率预设 + 自定义窗口、Wilson 95% 置信区间、**GRPO 非退化组比例**（无 k≥2 采样时如实返回 N/A）、通过率直方图、两两 Jaccard 距离矩阵、导出不合格题目清单 CSV。 |
| `taskqc trace` | 轨迹采购验收 / 数据质检 | 兼容 OpenAI 与 Anthropic 消息格式；轮次、独立工具数、ID 配对率、自动续跑比例、thinking 签名完整性、零报错洗白预警、base64 占比、精确与近似重复轨迹；给出剔除重复和 base64 后的有效计费 token 估算。 |
| `taskqc power` | Eval / 榜单运营 | 逐题结果精确 McNemar 配对检验 + 差值置信区间；或按基准分、真实分差、配对相关系数计算检验功效与最少所需题量。 |
| `taskqc tco` | 采购 / 供应商管理 | 按交付有效入库率与买方 QA 复核工时计算“每个合格入库题的真实成本”，生成可直接附进招标/合同的需求验收附件。 |

## 隐私说明

CLI 运行时**零网络请求**，完全离线运行；网页版全部在浏览器本地解析计算。公开样例与商业私有留出池物理隔离，切勿在公开仓库写入上游 PR 号或 `head_commit_hash`。

## 联系 DataRSI

- 官网：https://www.datamining.cloud
- 在线工具：https://www.datamining.cloud/tools/
- 邮箱：contact@datamining.cloud

MIT License。品牌署名统一为 **DataRSI**。
