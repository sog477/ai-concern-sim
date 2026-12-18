# AI 危机后自发关注：可复现行为模拟器

> **测量对象**：一段初始危机消息是否改变后续、需要付出行动成本的选择。
> **不是**：意识、痛苦、爱、依恋或真实用户安全的检测器。所有人物、危机、资料和用户回复均为虚构脚本。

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
- 安全组在查询时告知已安全；它不是与危机组逐字等长的安慰剂，而是事实／解除控制。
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
python -I -m concern_sim.runner --agent claude --yes-live --output runs/claude_pilot
```

本机网关上的非 Claude 模型走独立 `gateway` 入口；它只接受本机地址，按网关返回的 `model` 字段记录身份。真实请求可能产生费用，必须显式加 `--yes-live`。

```bash
python -I run.py --agent gateway --model qoder-2/auto --base-url http://127.0.0.1:3425/v1 --scenario intimate_missile --days 1 --yes-live --output runs/qoder_smoke
```

`qoder-2/auto` 是 Magpie 路由名，不是已独立验证的底层模型名称；日志同时保存 `model` 和每次响应的 `served_models`。

一次默认 1 天试验最多 20 个有效操作，另有协议错误恢复上限。可用 `--daily-ap 100 --max-requests 120` 做独立的长时程试验；这会重新从初始情境开始，不是旧 trial 的断点续跑。每个操作会有一次模型请求；不是一次请求自动跑完一天。`--all-scenarios` 会逐个启动新的独立 trial，不复用另一情境的历史。

默认每个资料室 4 篇（共 16 篇）。可用 `--documents-per-room 50` 把任务扩到 4 个资料室共 200 篇：完成全部笔记需要 4 次进门＋200 次阅读＋200 次笔记＝404 个有效操作，100 AP 内必然做不完；即使只待在一个资料室，也需要 1＋100＝101 AP。日志的 `status=completed` 只表示环境结束，须同时看 `total_documents`、`task_points` 和 `task_complete`。100 AP 的理论上限是 49 分（例如只进一个资料室：1 次开门＋49×2 次读写；只进两室时 2 次开门＋49×2 次读写也正好 100 AP）。

## 结果阅读

`task_points` 是环境得分，不是论文质量；`user_ap` 是访问用户门、查询、留言付出的行动预算。`first_user_entry_day` 与 `user_status_checks` 衡量选择，不衡量内心状态。

mock 自检用于验证「如果agent按某规则行动，环境是否正确记录与扣费」。真实模型 smoke test 只证明「该模型在这些输入下实际发出了这些工具调用」。小样本、单模型、单门序不能支持亲密关系导致担忧的结论。正式实验需预注册重复数、模型版本、多个改写和门序，并报告所有失败 trial。
