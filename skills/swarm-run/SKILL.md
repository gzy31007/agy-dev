---
name: swarm-run
description: "Executes delivery and independent blind review for software engineering and everyday knowledge-work tasks from a /agy-dev:to-spec or /agy-dev:spec-grill spec, or a settled session plan (/agy-dev:grilling, /plan, ui-audit, roadmap slices, or /agy-dev:debug-fix diagnoses), routing by task intent to on-demand domain lenses powered by dynamic run_workflow and native /swarm. 用于规划或需求收敛后进入执行交付与独立盲审（研发改动或学习办公文档）；勿用于需求追问、长期路线图规划或仓库发版。"
---

# swarm-run · 双模执行与独立盲审

围绕「交付执行 + 独立盲审」完成任务闭环，同时服务软件研发与日常学习办公两类场景。
入口可读取 `/agy-dev:to-spec` 或 `/agy-dev:spec-grill` 产出的 `Spec: <8位id>`（支持 `<slug>`、`<短码>/<slug>`、完整 UUID 或本地 Spec 路径），也可直接消费当前会话内 `/agy-dev:grilling`、`/plan`、`ui-audit`、路线图切片或 `/agy-dev:debug-fix` 已定结论。

## Workflow

1. **载入契约、细化附页与告警确认**：若上下文提供 `Spec: <ref>`，先运行 `scripts/resolve_spec.py --ref <ref>` 定位主 Spec，直读主 Spec 正文及 `details` 清单中的全部细化附页（仅对既有输入路径做轻量存在性核验，避免重复通读全量材料；若 Spec 含双链关联老 Spec，仅按需只读锚点，严禁递归展开全文）。
   若 `resolve_spec.py` 返回非空 `unresolved_questions`、`unresolved_todos`、`draft_details` 或 `warnings`，开跑前先提示用户确认是否带告警继续或先回 `/agy-dev:spec-grill` 收口；无前置契约时按对应领域透镜快速盘点规范、资料与豁免项。
2. **按任务本质语义分流**：严禁以 `.git` 目录存在与否推断场景，一律按目标与交付物语义分流：
   - 涉及代码、配置、构建、测试或架构改动 → 走研发执行路径（加载 `references/engineering-run.md`）。
   - 涉及调研、论文、报告、学习笔记、制度方案或文档编撰 → 走知识与文档路径（加载 `references/knowledge-workflow.md`）。
   - 同时含写代码与写报告的混合任务 → 开跑前用一句话向用户确认分流路径，默认先收敛主目标再衔接次目标。
3. **按需挂载领域透镜执行**：按所选透镜组织摸底、资料消化与正文或代码产出。
   广度读入摸底与多源消化优先采用动态 `run_workflow` 短脚本（带 `with_budget` 并发与超时护栏）；仅在研发多模块并行写盘且需共享工作树协作时启用原生 `/swarm`。全程严禁任何子代理或 `/swarm` 工位修改 Spec 文件。
4. **独立盲审与定向热修**：产出就绪后先锁定基线快照，再派生干净、严格只读的专职角色盲审挑刺。
   高风险或复杂任务通过动态 `run_workflow` 并发多视角盲审，待全部已派审查员均对最新基线回报完毕并由主控去重合并为单一编号清单后再定向热修或放行；纯微调豁免规则见对应透镜，连续返工满 2~3 轮即熔断交用户裁决。
5. **交付回签与后续衔接**：核验成品完整、盲审期间基线零篡改、工作区无残留临时草稿。
   若本轮研发任务携带 Spec，终审全员通过后由主会话运行 `scripts/resolve_spec.py --ref <id> --record --stage run --branch <分支> --reviewed-sha <8位SHA> --note "<实跑证据与关键要点>"` 回写底部交接区（严禁改写人类正文；若承接跨会话断点，经 `--extra-sessions` 一并合并上游断点 UUID；无 Spec 的轻量直跑任务跳过回写）。
   研发交付末尾单行输出最新已审短码 `Reviewed: <8位SHA>`（若带 Spec 同时单行输出 `Spec: <8位id>` 供 `/agy-dev:swarm-ship Spec: <8位id>` 自动接棒；审后新增未审实质改动须先补跑增量盲审，即使用户口头要求「ship / 合入 / 发版」，一律交 `/agy-dev:swarm-ship` 跑机械预检）。
   交付前必做收尾自检：凡本轮发生过返工、校验报错或阻塞，带 Spec 时引导在新会话运行 `/agy-dev:swarm-retro Spec: <8位id>`，无 Spec 时单行输出 `Retro: <8位小写短码>` 并提示运行 `/agy-dev:swarm-retro`；顺风零卡点时省略。

## 场景分流与基线对照

| 场景类别 | 挂载透镜 | 过程产物去向 | 基线锁定方式 | 盲审角色 |
| --- | --- | --- | --- | --- |
| 软件研发改动 | `references/engineering-run.md`（多模块加挂 `references/swarm-collaboration.md`） | 隔离工作树或目标目录，零临时草稿污染 | 锁定版本快照或文件指纹 | `agy-code-reviewer` |
| 学习办公与文档 | `references/knowledge-workflow.md` | 中间草稿入会话 `scratch/`，成品直落目标路径 | 记录成品校验指纹或版本快照 | `agy-doc-reviewer` |
| 混合型任务 | 开跑前一句话确认分流后分别挂载对应透镜 | 按各阶段目标分离存放，严禁混写 | 分阶段独立锁定并盲审 | 按阶段调用对应角色 |

## 混合双引擎与专职角色

| 引擎或角色 | 定位与权限边界 | 适用时机 |
| --- | --- | --- |
| 动态 `run_workflow` | 现场拼装短 Python `Script`，不固化静态业务脚本；必带 `with_budget` 限制并发数与超时（不设 `max_tokens`） | 广度摸底、多源资料并行消化、多视角只读盲审汇总 |
| 原生 `/swarm` | 提供隔离共享工作树与板面 P2P 横向直连，支持休眠热返工 | 仅限研发多模块并行写盘（路线 B） |
| `agy-scout` | 只读侦察与网页查阅（`[read_file, search_web]`） | 跨文件摸底、多源资料并行精读与事实检索 |
| `agy-code-reviewer` | 验真盲审员，可跑命令禁写盘（`[read_file, run_command, manage_task]`） | 研发单模块与多视角代码独立盲审 |
| `agy-doc-reviewer` | 文档审校盲审员（`[read_file, search_web]`） | 学习办公成品事实出处、逻辑遗漏与可读性盲审 |

> 在动态 `run_workflow` 中调用上述内置角色包时，统一传入无前缀短名 `type_name`（如 `type_name="agy-scout"`）。

## On-Demand References

- **研发代码、架构、配置或测试改动任务必读**：`references/engineering-run.md`。
- **论文、报告、调研、学习笔记或制度方案等知识与文档类任务必读**：`references/knowledge-workflow.md`。
- **研发多模块进入原生 `/swarm` 路线 B 时加载**：`references/swarm-collaboration.md`。
- **后端、状态机、API、持久化或 Web/3D 界面审查时传入**：`references/fault-checklist.md`（传入审查方绝对路径并要求先读再审）。

## On-Demand Scripts

- 入口携带 `Spec: <ref>` 时运行 `scripts/resolve_spec.py --ref <ref>`（加 `PYTHONDONTWRITEBYTECODE=1`）解析主 Spec、细化附页、告警与历史记录；研发终审通过后由主会话运行 `scripts/resolve_spec.py --ref <id> --record ...` 回写交接摘要与签名。

## Gotchas

- **先锁基线再派审**：派发独立盲审前必须先提交或记录校验指纹，审后核验基线零篡改；多视角盲审必须等全部已派审查员对最新 `HEAD` 均返回 `PASS` 方可清场放行。
- **Spec 仅主会话经脚本回写**：严禁让子代理或 `/swarm` 工位修改 Spec，也严禁手工改写 `---` 之上的人类正文区。
- **动态脚本零静态沉淀**：`run_workflow` 按当下任务现场拼装短脚本并挂载 `with_budget`（严禁设 `max_tokens`），禁止落地固化业务逻辑的静态 `.py` 脚本。
- **严防绕过发版预检**：验收后即使用户口头说「ship / 合入 / 发版」，一律交 `/agy-dev:swarm-ship` 跑机械预检，严禁在主干直接合入或推送。
