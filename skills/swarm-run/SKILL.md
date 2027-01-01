---
name: swarm-run
description: "Executes delivery and independent blind review for software engineering and everyday knowledge-work tasks from a /agy-dev:to-spec or /agy-dev:spec-grill spec, or a settled session plan (/agy-dev:grilling, /plan, ui-audit, roadmap slices, or /agy-dev:debug-fix diagnoses), routing by task intent to on-demand domain lenses powered by dynamic run_workflow and native /swarm. 用于规划或需求收敛后进入执行交付与独立盲审（研发改动或学习办公文档）；勿用于需求追问、长期路线图规划或仓库发版。"
---

# swarm-run · 双模执行与独立盲审

围绕「交付执行 + 独立盲审」完成任务闭环，同时服务软件研发与日常学习办公两类场景。入口支持 `/agy-dev:to-spec` 或 `/agy-dev:spec-grill` 产出的 `Spec: <8位id>`，也支持直接消费当前会话既定计划。

## Workflow

1. **载入契约与告警确认**：若提供 `Spec: <ref>`，先跑 `scripts/resolve_spec.py --ref <ref>` 定位主 Spec，直读正文与 `details` 附页，仅轻量核验输入路径（双链老 Spec 仅按需读锚点，严禁递归展开）。
   - 若返回非空 `unresolved_questions`、`unresolved_todos`、`draft_details`、`review_stale` 或 `warnings`，开跑前先请用户确认继续或回 `/agy-dev:spec-grill` 收口；无契约时按领域透镜快扫规范。
2. **按任务本质语义分流**：严禁以 `.git` 是否存在推断场景，一律按目标与交付物分流：
   - 涉及代码、配置、构建、测试或架构改动 → 走研发执行路径（加载 `references/engineering-run.md`）。
   - 涉及调研、论文、报告、学习笔记、制度方案或文档编撰 → 走知识与文档路径（加载 `references/knowledge-workflow.md`）。
   - 混合任务 → 开跑前一句话确认分流，默认先收敛主目标再衔接次目标。
3. **挂载领域透镜执行**：广度摸底与多源消化优先用动态 `run_workflow` 短脚本（带 `with_budget` 限并发与超时，严禁设 `max_tokens`）；仅研发多模块并行写盘时启用原生 `/swarm`。全程严禁子代理或工位改写 Spec。
4. **锁基线、独立盲审与结案核验**：
   - 派审前先锁定基线快照并确定应收回报清单，再派生干净只读专职角色盲审（高风险用 `run_workflow` 并发多视角）；全部审查员均对最新基线回报后，经 `scripts/review_kit.py audit-close` 核对结案完整性再热修或放行。
   - 纯微调豁免规则见对应透镜；连续返工满 2~3 轮即熔断交用户裁决。
5. **交付回签与后续衔接**：
   - 核验成品完整、盲审基线零篡改、工作区无临时残留。带 Spec 任务终审通过后，由主会话运行 `scripts/resolve_spec.py --ref <id> --record --stage run --branch <分支> --reviewed-sha <8位SHA> --note "<证据>"` 回签。
   - 研发交付末尾单行输出 `Reviewed: <8位SHA>`（带 Spec 同时输出 `Spec: <8位id>`）；审后新增未审实质改动须先补跑增量盲审，发版合入一律交 `/agy-dev:swarm-ship`。
   - 收尾自检：本轮若发生返工、报错或阻塞，带 Spec 引导新会话跑 `/agy-dev:swarm-retro Spec: <8位id>`，无 Spec 输出 `Retro: <8位短码>`；顺风零卡点省略。

## 场景分流与基线对照

| 场景类别 | 挂载透镜 | 过程产物去向 | 基线锁定方式 | 盲审角色 |
| --- | --- | --- | --- | --- |
| 软件研发改动 | `references/engineering-run.md`（多模块加挂 `references/swarm-collaboration.md`） | 隔离工作树或目标目录，零临时草稿污染 | 锁定版本快照或 SHA-256 指纹 | `agy-code-reviewer` |
| 学习办公与文档 | `references/knowledge-workflow.md` | 中间草稿入会话 `scratch/`，成品直落目标路径 | 记录成品校验指纹或版本快照 | `agy-doc-reviewer` |
| 混合型任务 | 开跑前一句话确认分流后分别挂载对应透镜 | 按阶段分离存放，严禁混写 | 分阶段独立锁定并盲审 | 按阶段调用对应角色 |

## 混合双引擎与专职角色

| 引擎或角色 | 定位与权限边界 | 适用时机 |
| --- | --- | --- |
| 动态 `run_workflow` | 现场拼短 Python `Script`，必带 `with_budget`（禁设 `max_tokens`） | 广度摸底、多源消化、多视角只读盲审汇总 |
| 原生 `/swarm` | 隔离共享工作树与板面 P2P 横向直连，支持休眠热返工 | 仅限研发多模块并行写盘（路线 B） |
| `agy-scout` | 只读侦察与联网核查（`[read_file, search_web]`） | 跨文件摸底、多源精读与事实检索 |
| `agy-code-reviewer` | 验真盲审员，可跑命令禁写盘（`[read_file, run_command, manage_task]`） | 研发单模块与多视角代码独立盲审 |
| `agy-doc-reviewer` | 文档审校盲审员（`[read_file, search_web]`） | 学习办公成品事实、逻辑与可读性盲审 |

> 在动态 `run_workflow` 中调用内置角色统一传入无前缀短名 `type_name`（如 `type_name="agy-scout"`）。

## On-Demand References & Scripts

- **研发改动必读**：`references/engineering-run.md`（多模块加读 `references/swarm-collaboration.md`）。
- **学习办公与文档必读**：`references/knowledge-workflow.md`。
- **后端、状态机、API、持久化或 Web/3D 审查传入**：`references/fault-checklist.md`。
- **Spec 解析与回签**：`scripts/resolve_spec.py`（加 `PYTHONDONTWRITEBYTECODE=1`）。
- **三合一确定性审查工作台**：`scripts/review_kit.py`（提供 `brief` 变更快照、`check` 批量快检保尾运行器与 `audit-close` 发现及视觉结案核验，研发执行与盲审阶段调用）。

## Gotchas

- **先锁基线再派审**：派审前先提交或记录内容指纹，审后核验零篡改；多视角盲审须全员对最新 `HEAD` 返回 `PASS` 且通过 `audit-close` 方可放行。
- **Spec 仅主会话经脚本回写**：严禁子代理或 `/swarm` 工位改写 Spec 或手工改写人类正文区。
- **严防绕过发版预检**：即使用户口头要求合入或发版，一律交 `/agy-dev:swarm-ship` 跑机械预检。
