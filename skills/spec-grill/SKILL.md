---
name: spec-grill
description: "Co-authors a living engineering specification in Markdown while driving concise CLI decisions via ask_question until ready for /agy-dev:swarm-run. 用于软件研发开场起草活 Spec、传入既有 Spec 增量批注修订、专项共编细化附页或关联历史 Spec 并在 Markdown 阅读器精读手改、用 CLI 短弹窗逐轮拍板（触发词：spec-grill、活 Spec、交互式写 Spec、边看文档边拍板）；勿用于纯对话设计树追问（用 grilling）、共识后零追问固化契约（用 to-spec）、非代码学习办公文档或直接修改业务源码。"
---

# spec-grill · 研发活 Spec 交互共编

面向软件研发的活文档共编技能：正文坚持「保骨架原地扩写」面向人阅读，追问对比与拍板走 CLI 和 `ask_question` 弹窗，经共用机械预检定稿后在底部落盘 `## Agent 执行契约` 直连 `/agy-dev:swarm-run`。

## 落盘路径与四种入口守则

| 维度 | 强制约定 |
| --- | --- |
| 默认集中目录 | 经 `scripts/spec_cli.py init` 落盘到 `<spec-root>/<project>/<YYYY-MM-DD>-<slug>/spec.md`（优先 `AGY_SPEC_ROOT`，默认 `~/.agy-specs`，空开场用 `draft-<8位id>`），初始必为草稿，落盘后严禁改目录名，默认拦截落入业务 Git 仓 |
| 四种入口模式 | (1) 白纸新建：`init` 建 6 板块模板；(2) 增量修订：`resolve` 读既有 Spec 与近期 diff，原地补录严禁重排，推翻结论插单行 `> [!WARNING]`，修订期暂不动执行契约，定稿一次性刷新；(3) 细化附页：`detail` 拆页或 `--sidecar` 直入，追问期零碰主 Spec，定稿调 `detail-done` 原子回签；(4) 关联历史：`--link <old-id> --rel <rel>` 写双向链接，按需读老 Spec 锚点 |
| 写前重读与零改源码 | 每次写 Spec 前必先重读磁盘全文，用户手改与 `> [!QUESTION]` 批注为最高真相；追问期零改业务源码，仅主会话可经 `scripts/spec_cli.py` 写元数据与交接区 |

## Workflow

1. **按入口初始化并处理极简开场**：
   - 白纸新建调 `PYTHONDONTWRITEBYTECODE=1 python3 <spec-grill-dir>/scripts/spec_cli.py init --cwd . [--slug <slug>] [--link <old-id> --rel <rel>]` 按 `assets/spec-template.md` 建草稿。
   - **极简一句话开场默认先摸底**：用户首句仅给抽象方向且未要求自己先写草稿时，建好活 Spec 后直接衔接第 2 步轻量摸底，把现状事实与首批关键问题写入初版再请审阅；若用户明确先自己写或已附长稿，则保留空壳输出可点击链接与 `ask_question` 等待保存。
   - 增量修订调 `resolve --ref <ref>` 读取批注、`TODO:` 与交接记录；细化附页调 `detail --main <id> --topic <t>` 或 `detail --ref <id>/details/<t> --sidecar`。
2. **代码库只读摸底与暂存输入**：
   - 只读快扫仓库规范（`VERIFICATION.md`、`DESIGN.md`、`CODING_STANDARDS.md`、`GLOSSARY.md`、`docs/adr/*.md`、`AGENTS.md`、`.agents/rules/*.md`）与受影响源码、复用短板及守卫测试。
   - 将摸底查出的候选改动文件、旧标记、相邻入口与硬数值来源暂存会话 `scratch/probe.json`（供定稿预检扫描下游引用面），人类共编正文严禁泄漏源码路径。
   - 精读超 5 份文件或跨模块扫描时，主控枚举路径划清互斥边界，用 `run_workflow` + `with_budget` 并行派 `agy-scout` 返回带行号锚点摘要：

```python
async def scout_repo(scope):
    return await parallel(targets, lambda t: agent(
        f"只读摸底 {t}：返回现状事实、关键文件路径与行号、受影响守卫测试及冲突点。",
        schema={"type": "string"},
        role=f"Scout {t}",
        type_name="agy-scout",
        model="flash",
    ))

notes = await with_budget(scout_repo, max_agents=4, max_seconds=180)
for item in notes: log(item)
```

3. **保骨架原地扩写、拟落地文案预检与 CLI 拍板**：
   - 进入追问前读 `references/question-craft.md`。顶部切 `[!WIP]`，严格保留原 6 板块顺序原地扩写并保留用户口吻，严禁泄漏源码路径或置顶发问区。
   - 数值成为取舍前提时，区分外部平台硬限制（必查真源并比对同族全部变体）与本项目主动预算（直接声明）。
   - 向用户首次展示拟落地模板或文案微样板前，先调 `scripts/spec_cli.py check-snippet --cwd . --text "<样板>"` 按目标仓规则定向预检（外部仓自动降级提示对照规范文档，零误杀人类草稿）。
   - 选项拍板走 CLI 聊天框与 `ask_question`（每轮 2~4 题，推荐项置首加 `(Recommended)`）；行内 `- TODO: <引导>` 仅留 1~3 处开放空白供手填。若用户留决定并跳过 `ask_question`，视手改与批注为正式拍板直接推进。
4. **封板前主动查漏补缺、共用机械预检与分级冷眼预审**：
   - 首次提议定稿前，先做高感知体验查漏与运行时边界红队终检（路径隔离、权限拦截、污染防护、并发防撞），再按 `references/question-craft.md` 做端到端走查、反例施压与候选 ADR 筛选。
   - 经 `ask_question` 确认定稿后重读全文，在正文下方空 1 行加 `---` 并生成或刷新 `## Agent 执行契约`（受影响文件与锚点、不变量、`- [ ]` 验收判据与命令、风险与回滚）。
   - **共用定稿机械预检**：主会话运行 `scripts/spec_cli.py preflight --ref <id> --cwd .`（按需加 `--probe-file` 查批注/TODO/占位、卫生骨架、禁词、下游引用与硬数值真源）；失败先修齐，严禁带告警强改完成。
   - **分级自动独立冷眼预审**：凡涉跨模块改造、新协议/标记、公共契约变更或 `probe` 触及 `>=3` 核心文件，定稿前自动拉起 1 次干净只读子代理冷眼预审并核对版本一致性；超时、未返回或存未闭环阻断项严禁自动放行，简单小改跳过。
   - 通过后落签：主 Spec 调 `scripts/spec_cli.py record --ref <id> --stage <grill|rework> --status ready --note "..."` 锁指纹；附页调 `detail-done --ref <id>/details/<topic> --note "..."`。
5. **交接下游**：主 Spec 定稿后输出精炼摘要与单行 `Spec: <8位id>`，提示新会话运行 `/agy-dev:swarm-run Spec: <8位id>`；附页定稿输出所属主 `Spec: <main-id>`。

## Spec 视觉克制与排版约定

| 维度 | 强制规范 |
| --- | --- |
| 短词短句分要点 | 面向人阅读一律用短词短句 + 多级缩进要点（避长复合句），有序步骤用 `1. 2. 3.`，并列用 `- ` |
| Callout 与复选框 | 顶部仅 1 行状态条（`[!TODO]`/`[!WIP]`/`[!DONE]`）；`> [!QUESTION]` 留给批注；`- [ ]` 仅用于 `## Agent 执行契约` |
| 标题与标点卫生 | 标题上下不空行，仅 `---` 上方留 1 空行；全文纯半角标点（禁 `、`、`「」`、`“”`、`（）`、`：`、`，`、`。`）且零 emoji |

## On-Demand Assets, References & Scripts

- `assets/spec-template.md`：6 板块初始模板与头部元数据真源。
- `references/question-craft.md`：事实自查、探针判级、多路线对比与收口反例核验手册。
- `scripts/spec_cli.py`：主会话调用 `init`、`detail`、`detail-done`、`link`、`resolve`、`preflight`、`check-snippet`、`record`、`list`（加 `PYTHONDONTWRITEBYTECODE=1`）。

## Gotchas

- **绝不静默覆盖与重命名**：写前必重读并提醒保存；落盘后不改目录名，修订不重排原骨架。
- **附页隔离与零源码泄漏**：附页追问期零碰主 Spec；共编正文零源码路径，封板清零 `TODO:` 与 `> [!QUESTION]`，且共用机械预检未通过绝不切 `[!DONE]`。
