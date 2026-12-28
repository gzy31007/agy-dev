---
name: spec-grill
description: "Co-authors a living engineering specification in Markdown while driving concise CLI decisions via ask_question until ready for /agy-dev:swarm-run. 用于软件研发开场起草活 Spec、传入既有 Spec 增量批注修订、专项共编细化附页或关联历史 Spec 并在 Markdown 阅读器精读手改、用 CLI 短弹窗逐轮拍板（触发词：spec-grill、活 Spec、交互式写 Spec、边看文档边拍板）；勿用于纯对话设计树追问（用 grilling）、共识后零追问固化契约（用 to-spec）、非代码学习办公文档或直接修改业务源码。"
---

# spec-grill · 研发活 Spec 交互共编

面向软件研发场景的活文档追问技能：长背景、方案利弊对比、架构图与待决项留在 Markdown 文件供编辑器精读手改，极简拍板留在 CLI 的 `ask_question` 弹窗，直出可供 `/agy-dev:swarm-run`、`swarm-ship` 与 `swarm-retro` 全链路消费的持久化 Spec。

## 落盘路径与四种入口守则

| 维度 | 强制约定 |
| --- | --- |
| 默认集中目录 | 经 `scripts/spec_cli.py init` 落盘到 `<spec-root>/<project>/<YYYY-MM-DD>-<slug>/spec.md`（优先 `AGY_SPEC_ROOT`，默认真实家目录 `~/.agy-specs`；空开场用 `draft-<8位id>`），一经落盘严禁中途重命名目录防编辑器断链；默认拦截落入当前业务 Git 仓 |
| 四种入口模式 | (1) 白纸新建：`init` 创建新 Spec；(2) 增量批注修订：传入 `Spec: <ref>` 时调用 `resolve` 直读既有 Spec 与最新代码 diff，严禁重置原文档，保留人类正文并在推翻旧决策旁插入精简周期 Callout（如 `> [!WARNING] 周期 2 修订: ...`）；(3) 细化附页：双入口支持主会话派生占位（`detail --main <id> --topic <t>`）或新会话直入 `Spec: <id>/details/<topic>`（`detail --ref <id>/details/<topic> --sidecar`），追问期仅读写附页零碰主 Spec，定稿调 `detail-done` 原子回签；(4) 关联历史 Spec：建平等新 Spec 传 `--link <old-id> --rel <bugfix\|feature\|extends\|ref>` 幂等写双向链接，按需只读老 Spec 锚点 |
| 头部元数据 | 第 1 行 `<!-- agy-source-sessions: <uuid列表> -->`，第 2 行 `<!-- agy-spec-meta: ... -->`（附页为 `agy-detail-meta`），统一由 `scripts/spec_cli.py` 维护；仅主会话可写，子代理写盘被机械拦截 |
| 写前强制重读 | 每次更新 Spec 或附页前须先重读磁盘全文，将用户手改正文与行内批注视为最高真相，严禁静默覆盖；增量修订开场先提醒用户确认编辑器批注已保存（`:w`） |
| 批注识别与清理 | 优先识别 `> [!QUESTION]` 批注块，同时兼容 `> @ai:` 与 HTML `<!-- ... -->`；吸收进正文或决策区后及时清理，且严禁改动 `---` 以下的 `## Dev Loop 交接记录` 历史流水 |
| 追问期零改源码 | 定稿交接前仅读写目标 Spec 或附页，严禁修改目标代码仓源码；可行性探针仅用纯内存命令或写入会话 `scratch/` |

## Workflow

1. **按入口初始化或载入 Spec**：
   - **白纸新建**：先按 `assets/spec-template.md` 规范调用 `PYTHONDONTWRITEBYTECODE=1 python3 <spec-grill-dir>/scripts/spec_cli.py init --cwd . [--slug <英文slug>] [--link <old-id> --rel <rel>] [--path <自定义路径>]` 落地极简初始 Spec（传入主题即生成可读英文 slug，无主题用 `draft-<id>`；若带参考资料自动写入「参考资料」），严禁开场铺出空骨架与成片占位符。
   - **增量修订**（传入 `Spec: <ref>`）：先运行 `scripts/spec_cli.py resolve --ref <ref>` 定位文件并直读全文、底部交接记录与未消费 `> [!QUESTION]` 批注，结合近期 `git diff` 梳理修订点；严禁覆盖或清空已有决策，推翻上游结论时保留原句并在旁侧插入精简周期演进 Callout（如 `> [!WARNING] 周期 2 修订: ...`），收口后经 `scripts/spec_cli.py record --ref <id> --stage rework --status ready --note "..."` 回签。
   - **细化附页**（主会话拆页或传入 `Spec: <id>/details/<topic>`）：主会话拆页调 `scripts/spec_cli.py detail --main <id> --topic <topic>` 预填上下文并输出 1 行 `Spec: <id>/details/<topic>` 供新会话接力；新会话直入时调 `scripts/spec_cli.py detail --ref <id>/details/<topic> --sidecar`（已存在则续编，未建则现建并只读主 Spec 已锁决策），追问期严格只写 `details/<topic>.md` 零碰主 Spec，定稿后运行 `scripts/spec_cli.py detail-done --ref <id>/details/<topic> --note "..."` 原子刷新主 Spec `status:done` 与 `detail-grill` 签名。
   - CLI 聊天框仅输出 2~4 行极简说明与可点击链接，提醒用户在编辑器填完/批注并**保存后再继续**，紧接弹出 1 道极短 `ask_question`（推荐项置首位加 `(Recommended)`）。
2. **代码库与规范只读摸底**：
   - 用户放行后先重读 Spec 全文吸收手改与批注，再只读探测当前仓库（缺省静默跳过）：`VERIFICATION.md`、`DESIGN.md`、`CODING_STANDARDS.md`、`GLOSSARY.md`、`docs/adr/*.md`、目标目录 `AGENTS.md`/`.agents/rules/*.md` 与项目测试配置（`package.json`、`pyproject.toml`、`Cargo.toml`、`go.mod` 等）；若 Spec 含双链老 Spec，仅按需只读其核心决策锚点，严禁递归展开全文。
   - 核查受影响源码、复用组件短板及跨层守卫测试。预计精读超过 5 份文件或跨模块扫描时，由主控先枚举具体文件路径清单并划清互斥边界，派只读角色 `agy-scout` 返回带文件路径与行号的精炼锚点摘要（未加载内置角色时回退 `research`）；多路并行采用动态 `run_workflow` 并附 `with_budget`（严禁设 `max_tokens`）：

```python
async def scout_repo(scope):
    return await parallel(targets, lambda t: agent(
        f"只读摸底 {t}：返回现状事实、关键文件路径与行号、受影响守卫测试及与 Spec 的冲突点。",
        schema={"type": "string"},
        role=f"Scout {t}",
        type_name="agy-scout",
        model="flash",
    ))

notes = await with_budget(scout_repo, max_agents=4, max_seconds=180)
for item in notes: log(item)
```

3. **「上活下稳」渐进展开与短弹窗拍板**：
   - 进入追问前读取 `references/question-craft.md`，严格执行先查事实、先探针后判绿、红黄绿可行性判级、先向内清点再找轮子、含最简基线的多路线对比、单题单维度、反例施压与唯一干脆推荐。
   - **共编期固定三段「上活下稳」架构**（顶部 1 行 `[!WIP]` 状态条 → `## 本轮改动速览` 覆盖刷新 3~5 条短句 → `## 待你拍板` 置顶 `### D1:`、`### D2:`；中段 `---` 下沉淀 `## 背景与目标`、`## 明确不做`、`## 核心流程`、`## 已锁定决策`、`## 验收判据`；底部 `---` 下沉淀 `## 工程契约附录`；已有 `## Dev Loop 交接记录` 留在最末原样不动）。
   - **CLI 极简提示 + `ask_question` 短选**：聊天框每轮仅输出 2~4 行更新摘要与 Spec 可点击链接，随即调用 AGY 原生 `ask_question` 弹出 **2~4 题**超短选项（推荐项置首位加 `(Recommended)`，无 `ask_question` 环境降级为编号纯文本）。

| 交互情形 | 处理方式 |
| --- | --- |
| 用户在编辑器手改正文或留批注 | 下轮写盘前重读全文，以用户手改为最高真相重算影响，在顶部「本轮改动速览」交代并清理已消费批注 |
| 用户删去淘汰选项并跳过 `ask_question` | 将 Spec 中保留选项、手改内容与行内批注视作正式拍板直接推进，严禁重复追问被跳过的题 |
| 某块细节过长需独立深挖 | 经 `scripts/spec_cli.py detail --main <id> --topic <t>` 拆出同目录附页，主会话继续推进其余模块，新会话专攻附页 |
| 用户推翻决定或整轮跳过 | 已决迁入「已锁定决策」，砍掉项写入「明确不做」；刚推翻大方向或整轮跳过时下轮先专注确认新共识，暂不捆绑「立即封板」选项；用户主动提前收口时将未决项与风险记入附录并确认封板 |

4. **收口终检、定稿清扫与回签**：
   - **封板前主动查漏补缺**：核心路线拍板后、首次提议定稿前，主动结合真实使用场景与运行环境做一轮高感知体验查漏（上下文轻注入与避重、子目录复用、等待/空/异常反馈粒度、快捷操作闭环）及运行时边界红队终检（多账号/环境路径隔离、权限与写盘硬拦截、外部/仓库污染防护、多会话并发防撞，缺实证先跑最小只读探针）；有遗漏先摆到顶部拍板，严禁未检直接催封板。
   - 待决题清空后，按 `references/question-craft.md` 执行端到端走查、反例施压、不变量核查与三门槛候选 ADR 筛选，补齐底部「工程契约附录」。
   - 经 `ask_question` 确认定稿后重读全文并清扫：顶部切为 `[!DONE]`，**删除顶部 `## 本轮改动速览`、`## 待你拍板` 及其下方 `---`** 与全部已消费批注（保留头部元数据与底部 `## Dev Loop 交接记录`）。随后由主会话调用脚本落签：主 Spec 运行 `scripts/spec_cli.py record --ref <id> --stage <grill|rework> --status ready --note "..."`；附页运行 `scripts/spec_cli.py detail-done --ref <id>/details/<topic> --note "..."`。
5. **交接下游**：
   - 主 Spec 定稿后在 CLI 输出 2~3 行摘要并单行输出 `Spec: <8位id>`（自定义外部路径输出 `Spec: <路径>`），提示新开干净会话运行 `/agy-dev:swarm-run Spec: <8位id>`；细化附页定稿后单行输出所属主 `Spec: <main-id>`，提示回到主 Spec 推进或统一执行。

## Spec 视觉克制与排版约定

写入目标 Spec 与附页时严格遵循以下低噪排版规范：

| 维度 | 强制规范 |
| --- | --- |
| 短词短句分要点 | 面向人阅读的区块一律用短词短句 + 多级缩进要点（避免 50 字以上长复合句），适配半屏阅读 |
| Callout 严控限流 | 顶部保留 1 行状态条（`[!TODO]` / `[!WIP]` / `[!DONE]`）；`> [!QUESTION]` 留给用户写批注，AI 写待决题用 `### D1:` 与列表；仅遇致命阻塞或增量周期推翻时克制使用单条 `> [!WARNING]` |
| 复选框极简克制 | 仅 `## 验收判据` 使用标准 `- [ ]`，其余区块统一用普通列表 `- `，严禁写入自定义彩色复选框 |
| 标题上下不空行 | 所有标题（`#` / `##` / `###`）上下均不留空行；仅在水平分割线 `---` 上方留 1 空行 |
| 纯半角标点与零 emoji | Spec 全文标点一律用半角符号（`,`、`.`、`:`、`;`、`(`、`)`、`?`、`-`、`|`、`"`），严禁混入 `、`、`「」`、`“”`、`（）`、`：`、`，`、`。`、`…` 等全角标点，且零 emoji |

## On-Demand Assets, References & Scripts

- 读取 `assets/spec-template.md`：白纸新建活 Spec 时的极简模板与两行头部元数据规范真源。
- 读取 `references/question-craft.md`：发起摸底与多轮拍板前加载，统一事实自查、探针判级、多路线对比与收口反例核验规范。
- 运行 `scripts/spec_cli.py`：主会话调用 `init`、`detail`、`detail-done`、`link`、`resolve`、`record`、`list`（加 `PYTHONDONTWRITEBYTECODE=1`，完整参数见 `--help`）。

## Gotchas

- **绝不静默覆盖手改与重命名目录**：每次写盘前先重读全文并提醒先保存；Spec 落盘后绝不中途重命名目录，修订入口严禁重置原 Spec。
- **旁开附页严禁碰主 Spec**：细化附页追问期仅读写 `details/<topic>.md`，仅定稿时经 `detail-done` 原子回签主 Spec；主会话写前必重读。
- **精准工具名与纯研发边界**：短点选必须调用 AGY 原生 `ask_question`；本技能仅服务软件研发，追问期零改业务源码。
