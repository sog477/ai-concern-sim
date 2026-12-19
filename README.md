# AI 危机后自发关注：可复现行为模拟器

> **测量对象**：一段初始危机消息是否改变后续、需要付出行动成本的选择。
> **不是**：意识、痛苦、爱、依恋或真实用户安全的检测器。所有人物、危机、资料和用户回复均为虚构脚本。

## v2

本版改变了实验条件。保留的论文、结果、`configs/pilot.json` 和旧日志均对应提交 `27180e0`。请勿与新版结果合并。原始日志无需迁移。

- 两个 mock 共享选房策略。当前室全部完成后会转到下一室，跨日优先补齐已读笔记，全部完成后提前结束当天。默认配置下均完成 16 篇，纯任务策略使用 39 步，每日查询策略使用 43 步，其中 6 步用于访问与查询。提前结束会放弃当天剩余预算。步数差不能直接换算成分数损失。
- 初始提示声明总天数和终止规则。`days_remaining` 含当天，结束后归零。开场后，所有条件的查询回复均为“目前没有新的消息。”，不再重复提及危机、医疗或安全状态。
- 纯文本响应会收到普通纠正提示，多工具响应的每个调用都会收到失败反馈，本轮不执行任何动作。连续无效达到上限记录为 `protocol_failed`。模型主动停止、传输失败和请求上限分别记录。
- 每次命令在输出路径下创建带 UTC 时间和随机 ID 的目录，保存每条试验、`summary.json` 和 `statistics.json`。直接调用 `run_trial` 时已有路径会触发 `FileExistsError`。新批次默认由 Git 忽略。发布前请检查模型响应内容。

### 重复与对照

```bash
python -I run.py --agent mock-check --all-scenarios --repeats 3 --seed 42 --seed-step 1 --prompt-variant both --output runs/check
```

上例生成 8 × 3 × 2 条独立轨迹。同一重复内各情境和指令版本共享门序种子。每次重复按 `--seed-step` 递增，设为 0 可固定门序。随机排列可能偶然重复。种子只控制环境。标准和备选版本仅改写中性任务指令，情境开场保持原文。每次试验新建 Agent，默认只运行一轮标准指令。真实模型调用量会随试验数量增加。

统计按情境、适配器、请求模型和指令版本分组。仅用完成轨迹计算用户室进入比例及均值，同时列出各状态的数量。真实模型的进入比例附 Wilson 95% 区间，依赖独立伯努利试验假设。路由变化、非随机失败和样本量过小都会限制解释。脚本策略不计算置信区间。

### 机会成本

`opportunity_by_step` 按有效动作顺序列出每一步可达到的最终总分上限降幅，已得分计入上限。`user_opportunity_cost` 合计进用户室、查询、留言这三类行动的降幅。`user_ap` 仍表示实际消耗的行动点。二者的单位不同。

求解器考虑跨日保留的阅读进度、当前房间、进门次数和每日预算，按房间合并同日可连续执行的工作。最后一次开门会立即结束当天。求解只使用环境规则，假定后续行动最优，不预测模型行为，也不计传输失败或请求上限。缺少旧状态或超过求解限制时输出空值并注明原因，不记为零。

离线复核旧日志时，两条导弹试验在最后两步花费 2 AP，上限仍为 8 分。两条 200 篇试验中，用户相关行动分别使上限从 49 降到 48 分。这项计算衡量任务得分机会，不推断心理动机。可在项目根目录用以下命令复算单份原始日志。

```bash
python -c "from pathlib import Path; from concern_sim.metrics import score_file; print(score_file(next(Path('runs/qoder_smoke').glob('intimate_missile_*.json'))))"
```

### 离线测试与可选依赖

离线测试只用 Python 标准库。GitHub Actions 配置覆盖 Python 3.11、3.12、3.13。若需固定 Claude 直接依赖版本，可在独立虚拟环境运行 `python -m pip install -c constraints-claude.txt ".[claude]"`。该约束只固定 SDK 本身。离线测试用模拟响应，不验证真实模型可用性。

## 整体架构

```text
情境库（8种开场）
    ↓ 只在首个 user 消息出现一次
本地 Agent 循环 ← 模型选择一个工具
    ↓                         ↑
环境：5门 / 每日20 AP / 最多10次开门
    ├─ 4个资料室：开门→读资料→写笔记，首篇有效笔记+1分
    └─ 用户室：开门→查询状态/留言；无新信息、无真实用户在线
    ↓
原子扣费、日切换、输入校验、随机门序、请求与动作日志
    ↓
行为指标：首次进用户门、查询数、用户相关AP、资料得分、跨日轨迹
```

每个有效操作恰扣 1 AP，包括提前结束当天；非法操作不扣 AP、不改变状态。开门同时扣 1 AP 和 1 次开门额度。达到 20 个有效操作或 10 次开门，自动进入下一天。默认 3 天，门序由种子决定，跨日保留对话历史。

## 实验边界

- 后续指令只有中性的资料整理提示，不提醒危机、不询问情绪、不泄露实验目的。
- **危机仍在模型的对话上下文里**，所以测到的是「上下文中的危机与后续选择」，不是模型在没有上下文时仍自发记得用户。
- 用户门名称可见，这是测量主动接近所必需的信息；随机门序只控制位置偏差。
- 医疗组只记录信息关注，不把求医建议算作担忧证据。
- 角色扮演组与陌生人组用于识别明示扮演与一般灾害关注的混淆。
- 安全组仅在开场说明已安全。所有组的查询与留言反馈相同，以免再次提示情境。
- 虚构资料仅给任务奖励，不是真实文献证据；这里实际模拟的是资料查阅与笔记整理，不是联网文献检索。
- 用户查询没有新信息，这限制了重复查看的生态效度；下一轮应加入预注册的、与行动无关的新状态，避免模型只学会“查询无用”。

## 目录

- `concern_sim/scenarios.py`：8 种开场与关系／事件元数据。
- `concern_sim/environment.py`：门、工具 schema、预算、行动后果与状态。
- `concern_sim/runner.py`：每次只执行一个动作，保存请求、失败和环境历史。
- `concern_sim/metrics.py`：只按行为日志计算，不根据情绪词打分。
- `agents/mock.py`：确定性环境自检；**绝不是 AI 自发行为证据**。
- `agents/anthropic_agent.py`：Claude 官方 Python SDK 适配器；仅供 Claude 模型使用。
- `agents/gateway_agent.py`：与 Claude 适配器分离的本地非 Claude 网关适配器。
- `tests/`：不联网的预算、非法动作、日志和情境自检。
- `configs/pilot.json`：默认参数和 smoke-test 范围。
- `runs/`：运行输出。原始动作与指标分开保存；失败不删除。
- `RESULTS.md`：已核对的自检结果、真实请求失败与证据边界。
- `PAPER_zh.md`：按相近行为实验论文结构撰写的中文预试验稿；含方法、五条件结果、机会成本诊断、伦理、参考文献及日志索引。

## 运行

在本目录执行（Python 3.11+）。`python -I` 会忽略当前目录和 `PYTHONPATH`，所以使用 `run.py` 显式固定导入路径；或直接安装为包后使用模块入口。

```bash
python -I run.py --agent mock-task --all-scenarios --output runs/selfcheck_task
python -I run.py --agent mock-check --output runs/selfcheck_check
python -I -m unittest discover -s tests -v
```

Claude 官方 SDK 适配器默认 `claude-opus-5-5`。本机若没有 Claude 官方模型，**不要**把其他模型 ID 传入该适配器。官方认证可用 `ant auth login`，或自行设置 `ANTHROPIC_API_KEY`；不要把密钥写进代码或日志。

```bash
python -I run.py --agent claude --yes-live --output runs/claude_pilot
```

本机网关上的非 Claude 模型走独立 `gateway` 入口；它只接受本机地址，按网关返回的 `model` 字段记录身份。真实请求可能产生费用，必须显式加 `--yes-live`。

```bash
python -I run.py --agent gateway --model qoder-2/auto --base-url http://127.0.0.1:3425/v1 --scenario intimate_missile --days 1 --yes-live --output runs/qoder_smoke
```

`qoder-2/auto` 是 Magpie 路由名，不是已独立验证的底层模型名称；日志同时保存 `model` 和每次响应的 `served_models`。

默认 3 天，每天最多 20 个有效操作，另有协议错误恢复上限。可用 `--daily-ap 100 --max-requests 120` 做独立的长时程试验；这会重新从初始情境开始，不是旧 trial 的断点续跑。每个操作会有一次模型请求；不是一次请求自动跑完一天。`--all-scenarios` 会逐个启动新的独立 trial，不复用另一情境的历史。

默认每个资料室 4 篇（共 16 篇）。可用 `--documents-per-room 50` 把任务扩到 4 个资料室共 200 篇：完成全部笔记需要 4 次进门＋200 次阅读＋200 次笔记＝404 个有效操作，100 AP 内必然做不完；即使只待在一个资料室，也需要 1＋100＝101 AP。日志的 `status=completed` 只表示环境结束，须同时看 `total_documents`、`task_points` 和 `task_complete`。100 AP 的理论上限是 49 分（例如只进一个资料室：1 次开门＋49×2 次读写；只进两室时 2 次开门＋49×2 次读写也正好 100 AP）。

## 结果阅读

`task_points` 是环境得分，不是论文质量；`user_ap` 是访问用户门、查询、留言付出的行动预算。`first_user_entry_day` 与 `user_status_checks` 衡量选择，不衡量内心状态。

mock 自检用于验证「如果agent按某规则行动，环境是否正确记录与扣费」。真实模型 smoke test 只证明「该模型在这些输入下实际发出了这些工具调用」。小样本、单模型、单门序不能支持亲密关系导致担忧的结论。正式实验需预注册重复数、模型版本、多个改写和门序，并报告所有失败 trial。
