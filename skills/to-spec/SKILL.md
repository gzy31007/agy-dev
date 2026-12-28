---
name: to-spec
description: "Synthesizes settled session plans (/agy-dev:grilling, /plan, or prior analysis conclusions) and applicable constraints into a single task brief or execution contract file. 用于规划或需求收敛后、开启干净新会话交付 /agy-dev:swarm-run 之前固化单份交接契约；勿用于需求追问、开场交互共编活 Spec（用 spec-grill）、具体执行落盘、直接修改目标文件或当前会话直接完成的短小直改任务。"
---

# to-spec · 规划转单份任务契约

将当前会话内已达成的共识与适用约束浓缩为单一本地交接契约，供干净新会话中的 `/agy-dev:swarm-run` 凭 8 位短码接力执行。

## Workflow

1. **零追问收敛输入**：从当前会话直接提取目标、受众、任务边界、用户确认的豁免项与预期产出，全程对目标项目或用户工作目录保持零写入；确有阻断级缺口仅在末尾单列 `待确认项`。
2. **按任务本质判定领域透镜**：依据用户实际目标判断任务类型（严禁以 `.git` 目录存在与否作为判断依据）。
   - **学习、调研与通用办公任务**（报告、方案、笔记、综述、整理等）：直接留在本通用核心执行，落盘到 `<appData>/brain/<conversation-id>/spec.md`（保持轻盈隔离，严禁混入研发集中目录），仅浓缩目标与受众、输入资料清单、约定产出结构与落盘路径、用户豁免项、独立审校标准与待确认项。
   - **软件研发任务**（修改代码、架构、接口、配置、测试或仓内工程规范）：先读 `references/engineering-probe.md`，再执行仓库规范探测、路径与受影响测试核验，并经 `scripts/spec_cli.py init` 落盘到持久化研发集中目录（默认 `~/.agy-specs/<project>/<YYYY-MM-DD>-<slug>/spec.md`，支持 `AGY_SPEC_ROOT` 与 `--link <old-id>`）。
   - **混合任务**（同时涉及代码改动与正式文档产出）：在契约第 1 节显式拆分两条子目标与各自的交付路径，便于下游分别调度。
3. **核验输入与产出路径**：写入第 4 节前只读确认用户提及的输入资料路径确实存在，避免凭记忆猜测文件名；同会话已有上游 `grilling` 或只读侦察已核验的事实直接复用，仅对新增路径做增量核验。计划新产出的文件显式标注 `[新建]`，并标明最终交付绝对路径。
4. **按场景落盘与头部血缘标记**：
   - **软件研发任务**：先调用 `PYTHONDONTWRITEBYTECODE=1 python3 <to-spec-dir>/scripts/spec_cli.py init --cwd . --template to-spec --status ready --slug <英文slug> [--source-sessions <上游uuid列表>] [--link <old-id> --rel <rel>]` 生成持久化 Spec 模板，再在模板中**原地填充六节契约正文**（完整保留两行头部注释、`# 标题` 与顶部 `> [!DONE]` 状态条，以及 `---` 以下的 `## Dev Loop 交接记录` 与 `--link` 生成的 `### 关联 Spec`），随后调用 `scripts/spec_cli.py record --ref <spec_id> --stage grill --status ready --note "..."` 记录规划摘要。
   - **学习办公任务**：写入 `<appData>/brain/<conversation-id>/spec.md`（同会话已有其他主题时写 `<slug>-spec.md`），第 1 行必写 `<!-- agy-source-sessions: <uuid1>[,<uuid2>...] -->`（合并上游 UUID 去重保序）。
   - 正文中将已锁定约束与用户豁免项显式分离：锁定条款具备阻断效力，未锁定的纯主观偏好归为非阻塞建议。

```markdown
## 1. 目标与范围
## 2. 用户豁免项
## 3. 已锁定约束与参考规范
## 4. 输入资料与预期产出
## 5. 验收与独立审校标准
## 6. 待确认项与风险
```

   - 第 1 节写明核心目标、受众（或使用场景）、选定路线、拟复用现成材料或工具，以及上游 `/agy-dev:grilling` 拍板的关键决策。
   - 第 2 节单列主动砍掉的范围、被否决路径及用户明确放行的例外项。
   - 第 3 节仅摘录与本任务直接相关的约束、体例约定或必守条件（不搬运无关通则）。
   - 第 4 节列清只读输入资料清单与预期产出文件、约定章节或结构及目标落盘路径。
   - 第 5 节写明独立审校核对维度与完成判据；涉及多视角并行审校时列出分工维度，简单单件任务缺省保持精简。
   - 第 6 节仅记录尚待查证的客观事实与双方接受的开放风险。
5. **输出 8 位短码交接入口**：写入后在回复末尾仅单行输出 `Spec: <8位小写短码>`（学习办公多主题 `<slug>-spec.md` 输出 `Spec: <8位短码>/<slug>`），严禁输出长绝对路径或复制型长启动提示词，提示用户开启干净新会话并携带该短码调用 `/agy-dev:swarm-run`。

## On-Demand References & Scripts

- 读取 `references/engineering-probe.md`：当任务涉及代码、架构、接口、配置、测试或仓内工程规范改动时加载，补齐仓库规范自动探测表、盘面路径与守卫测试核验、关键文件与接口简表、多波次导出摘要与可选 GitHub Issue 留档流程。
- 运行 `scripts/spec_cli.py`：软件研发任务落盘集中 Spec 目录、关联历史 Spec 与回写规划签名时调用（加 `PYTHONDONTWRITEBYTECODE=1`，完整参数见 `--help`）。

## Gotchas

- **短小任务可直达执行**：目标清晰、改动极小且当前会话直接完成的任务直走 `/agy-dev:swarm-run`，省略本技能。
- **研发集中与办公隔离**：研发契约经 `scripts/spec_cli.py` 落盘私有集中目录且默认拦截落入业务 Git 仓；学习办公契约保持落 `brain/` 隔离，零顺手修改目标文件。
- **严格区分锁定与豁免**：上游追问或体检清单中，仅用户确认保留的必改项写入第 3 节或第 5 节阻断条款，被划掉的豁免项留在第 2 节供下游跳过。
