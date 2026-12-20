---
name: swarm-run
description: "Executes pure build+review implementation in Antigravity from a /agy-dev:to-spec artifact or settled session plan (/agy-dev:grilling, /plan, ui-audit, roadmap slices, or /agy-dev:debug-fix bug diagnoses), enforcing locked repo norms via single-module subagent review or parallel /swarm workers. 用于规划或需求收敛后进入编码与独立审查；勿用于需求追问、长期路线图规划或迁移 devloop 仓库。"
---

# swarm-run · AGY 原生实现与独立审查

围绕纯 `build + review` 完成代码实现、仓库规范遵循与独立验收；支持读取 `/agy-dev:to-spec` 产出的 `Spec: <path>`，也支持直接消费当前会话内 `/agy-dev:grilling`、`/plan`、`ui-audit`、路线图切片或 `/agy-dev:debug-fix` 排障结论。

启动多模块并行编码时使用宿主 `swarm` 工具集，并按 `swarm_pane` 约定在对应工位 `<appData>/brain/<conversation id>/` 维护 `plan.json` 与 `Screenshot: <absolute path> | <不超过10词说明>` 时间线截图，保持仓库零临时产物写入。

## Workflow

1. **载入契约与规范锁定**：若上下文提供 `Spec: <path>`，直读其目标、豁免项、锁定规范与验收命令，信任上游契约并仅对既有文件路径与受影响测试做轻量存在性核验，避免重复通读全量业务源码；若直接从当前会话进入且无前置 spec，则现场快扫 `VERIFICATION.md`、`DESIGN.md`、`CODING_STANDARDS.md`、`GLOSSARY.md`、`docs/adr/*.md`、目标目录 `AGENTS.md` 与 `.agents/rules/*.md`（缺省静默跳过），将适用条款与用户豁免项内联写进后续全部 `brief`（锁定条款作阻断项，未锁定主观润色归非阻塞建议）。跨波次切分或无契约直入且需跨越多个文件摸底时，派 1 名只读调研子代理（`research`，默认模型 `Gemini Helium (Medium)`）扫描并仅返回「文件路径、关键接口/符号与受影响测试」精简清单。若存在 `VERIFICATION.md`，审查时优先按其启动方式、冒烟路径与高风险不变量核验，并与 `references/fault-checklist.md` 互补。若上游 `Spec` 或 `/agy-dev:grilling` 结论包含选定实现路线、拟复用现成方案或已确认 Prototype 路径与保留要素，一并内联进编码与审查 `brief`：编码须按项目工程规范重写而避免直接照搬草稿代码，审查按锁定设计要素核对视觉与交互还原度。
2. **范围分流与分支基线**：存在 Git 仓库时切出独立集成分支 `feat/<主题>` 并记录 `split_base_sha`；无 Git 临时目录原地推进。仅在存量高风险改动边界存疑或指定模型无精确匹配时停下确认，其余默认直跑。

### 路线 A：单文件或强耦合单模块（直改 + 子代理独立审查）

1. 主会话直接完成编码与真实运行验证，在汇报中说明跳过多编码工位的原因。
2. 派审前锁定快照：有 Git 仓库时先在 `feat/<主题>` 提交一次本地变更并记录 `HEAD` SHA（无 Git 目录记录目标文件校验指纹）；若契约或 `/agy-dev:grilling` 摘要含已确认的候选 `docs/adr/NNN-*.md` 或 `GLOSSARY.md` 更新，在此次提交一并落盘；仅纯文案或一两行拼写微调豁免独立审查。
3. 派生 1 名干净、具备命令执行权限的新子代理（如 `self`，跳过无壳沙盒 `research` 代理），传入目标范围、锁定规范、项目 `VERIFICATION.md`（路径或锁定条款，如有）、用户豁免项、只读禁止改盘约束，以及按需传入 `references/fault-checklist.md` 绝对路径。
4. 审查结束后核验 `git status --porcelain` 为空且 `git rev-parse HEAD` 等于派审前 SHA（无 Git 目录复核文件指纹一致），确认零篡改。

### 路线 B：多模块可并行切片（原生 `/swarm` 编队）

1. **切片并行**：冻结独占文件切片并拉起 `workspace:"share"` 编码工位前，先对各切片内的既有文件路径做只读存在性核验（防拼写猜测，真正新增文件显式标注 `[新建]`），并围绕变更的符号、接口或行为契约搜索测试与夹具目录，将全部受影响断言文件提前干净划入对应切片。再拆出 2~3 个互斥文件切片派给 `workspace:"share"` 编码工位，在 `brief` 内联契约、锁定规范、验收命令与交付闭环硬约束：主控在 `brief` 中引用外部产物路径（如 `Spec: <abs_path>`）一律传绝对路径，并将工作树路径禁令置顶写在全部 `workspace:"share"` 与 `workspace:"branch"` 工位（含后续 `integrator` 与返工工位）的 `brief` 顶部：明示首轮严禁将文件清单里的相对路径直接传入 `read_file`、`edit_file`、`write_file`，须先经系统上下文 `Active Workspaces` 或 `pwd` 确定自身工作树绝对路径再拼接全路径；`brief` 中的独占文件列表统一采用 `<WORKTREE>/...` 前缀（如 `<WORKTREE>/backend/tool_policy.py`）而非裸相对路径；工位仅改独占文件（严禁修改 `docs/adr/`、`GLOSSARY.md`、`DESIGN.md` 等公共文档）、真跑构建与单测，并明确异步测试与复测纪律（同步适用于 `integrator` 与返工工位）：启动耗时后台测试或构建后直接结束回合静默等待系统完成通知（无需调用 `swarm_wait`，严禁用 `manage_task` 循环轮询进度），定向测试失败修补后须先复跑该定向用例转绿，再运行长耗时全量回归；验证通过后立即完成本地提交、通过 `git rev-parse HEAD` 原样复制完整 40 位 SHA（严禁手抄或截断），并立刻在板面发 `@coordinator [done]` 回传分支、完整 SHA、改动文件、命令与退出码，严禁未提交或未回报就停在 `waiting`。
2. **核验、独立合流集成与统一销毁**：并行期间主控经 `swarm{action:"status"}` 巡检时，注意 `waiting` 同时涵盖工位挂起等待后台异步命令完成的情形；若工位工作树存在未提交改动且未明显超出常规测试耗时，先静待其后台测试结束回报，仅当工作树干净无进展或明显超时仍无回报时再发 `@<worker>` 核查，避免因同伴刚完工而误打断正在跑测试的工位。并发开发切片完成后，主控先逐个核验各开发工位 `git status --porcelain` 为空，一律直接执行 `git -C <worker_worktree> rev-parse HEAD`（或解析工位分支 ref）获取权威 `<worker_sha>`（勿直接信任板面消息正文里抄写的提交号），并确认 `git diff --name-status <split_base_sha>..<worker_sha>` 零越界。核验通过后暂不销毁开发工位，改从当前 `feat/<主题>` 拉起 1 名干净的独立工作区合流集成工位 `integrator`（`workspace:"share"`，默认模型 `Neon High`），传入 `split_base_sha`、全部权威 `<worker_sha>`、锁定规范、验收命令、待落盘的候选公共文档（`docs/adr/NNN-*.md`、`GLOSSARY.md` 等，如有）与跨模块联调或端到端测试任务，并沿用上述异步等待与定向优先复测纪律。`integrator` 在自身共享工作区内依次合入全部开发提交、解决合并冲突、单写者落盘公共文档、补写并实跑跨模块端到端测试与全量验证、修复联调报错，验证全绿后完成本地提交、通过 `git rev-parse HEAD` 原样复制完整 40 位 SHA 并在板面回报 `@coordinator [done]`。主控核验 `integrator` 工作树为空并通过 `git -C <integrator_worktree> rev-parse HEAD`（或解析工位分支 ref）获取权威 `<integrator_sha>`，对 `feat/<主题>` 执行单次零冲突 `git merge --ff-only <integrator_sha>`，用 `git log` 确认提交落库后再统一 `kill` 全部开发工位与 `integrator`（严禁在合流提交落库前提前 `kill` 开发工位）。
3. **从零独立审查**：记录当前 `HEAD`，从零新建 1 名只读 `reviewer`（`workspace:"inherit"`，严禁 `fork` 主控），在 `brief` 中显式传入目标范围、锁定规范、项目 `VERIFICATION.md`（路径或锁定条款，如有）与用户豁免项；仅认现场实跑、真实 diff 与时间线截图；结束后核验 `git status --porcelain` 为空且 `HEAD` 未变化。
4. **返工与熔断**：命中阻断 P1 时，主控仅允许就地处理「单文件、原因明确、几行即可改完且无需翻查大报错日志」的极小单点微调并提交复验；凡涉及 2 个及以上文件、需排查报错日志、或涉及逻辑与测试改写的返工，一律从最新 `HEAD` 起 1 名新命名 `workspace:"share"` 修复工位（默认模型 `Helium High`）在 swarm 内修完提交（沿用交付闭环、异步等待与定向复测纪律及权威 SHA 核验），主控快进合入并销毁后再复验；满 2~3 轮或连续两轮同错即熔断交人工裁决。

### 模型、端口与交付规则

| 维度 | 约束 |
| --- | --- |
| 模型选择 | 只读摸底子代理 `research` 默认选用 `Gemini Helium (Medium)`；路线 B 普通编码工位与 P1 返工修复工位默认选用 `Helium High`，合流集成工位 `integrator` 默认选用 `Neon High`（`/swarm` 派发前先调 `swarm{action:"models"}` 核对精确标识，无精确匹配时停下确认）；审查员与审查子代理默认省略 `model` 继承主会话模型（用户显式指定特定或视觉模型时再核对切换） |
| 端口与进程 | 并发切片须起服时在 `brief` 分配互不重叠端口与独立浏览器会话名，同命令退出前清理子进程，禁用裸后台 `&`；审查阶段单线程运行 |
| 工作树卫生 | 运行 Python 测试附带 `PYTHONDONTWRITEBYTECODE=1`，交付前清理 `__pycache__` 等未跟踪临时产物，确保 `git status --porcelain` 为空 |
| 分支与交接 | 有 Git 仓库默认停在 `feat/<主题>` 待抽检，验收通过后交由 `/agy-dev:swarm-ship` 完成合主干、PR 交接或发版；无 Git 原型在交付摘要末尾附三行「选了啥 / 毙了啥 / 为啥」 |
| 复盘衔接 | 发生返工、命令报错或阻塞时，交付末尾打印当前主会话 ID 与子工位/子代理 ID 列表并提示 `/agy-dev:swarm-retro`；顺风零卡点时省略 |

## On-Demand References

- 涉及后端、状态机、API、持久化或 Web/3D 界面改动时，先向审查子代理或 `reviewer` 的 `brief` 传入 `references/fault-checklist.md` 绝对路径并要求先读再审。

## Gotchas

- 单模块直改后必须先本地提交锁定 `HEAD` 再派审，脏树派审无法通过 `git status` 检测静默改码。
- 单模块审查必须使用可运行命令与浏览器的干净子代理，避免无壳沙盒代理跳过真实验证。
- `kill` 会永久销毁 `share` 工作区，必须待 `integrator` 合流提交快进落入 `feat/<主题>` 并用 `git log` 确认落库后，再统一 `kill` 全部开发工位与 `integrator`。
- 主控严禁直接承接合流后跨模块端到端排错、公共文档批量编写或涉及 2 个及以上文件的 P1 返工，统一交由 `integrator` 或新起 `share` 修复工位在独立工作区内闭环。
- 路线 B 冻结独占文件切片前，须先核实全部既有路径在磁盘存在并检索测试与夹具目录，避免工位中途撞上拼错文件名或漏列测试文件而被迫扩权。
- 路线 B 编码工位 `brief` 须明示交付闭环，主控合流前一律以工位工作树 `rev-parse HEAD` 或分支 ref 为准，勿直接采用消息正文抄写的 SHA。
- 派发 `workspace:"share"` 或 `workspace:"branch"` 工位时，外部产物路径（如 `Spec: <abs_path>`）一律传绝对路径，将首轮绝对路径禁令置顶写在 `brief` 顶部，并将独占文件列表写为 `<WORKTREE>/...` 前缀而非裸相对路径，避免工位首轮照抄相对路径触发权限报错。
- `swarm{action:"status"}` 的 `waiting` 也包含工位静默等待后台异步命令完成的情形，主控切勿仅因同伴刚完工且看到另一工位呈 `waiting` 与脏树就立即发消息打断。
- 路线 B 编码工位、`integrator` 与返工工位启动耗时后台测试或构建后直接结束回合静默等系统通知（无需调 `swarm_wait`，禁止用 `manage_task` 轮询），定向测试失败修补后须先复跑该定向用例转绿再跑全量回归。
