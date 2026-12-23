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

### 路线 B：多模块可并行切片（原生 `/swarm` 群体协作）

进入路线 B 前先加载 `references/swarm-collaboration.md`。本路线面向 2~5 人日常功能小队：保留独立共享工作区与从零盲审隔离，放开板面横向直连与终审前休眠热返工，由主控严守**入库闸**与**放行/熔断闸**两道垂向闸口。

#### 1. 切片冻结与编队开局

- **盘面核验与共享契约锁定**：冻结独占文件切片前，对各切片既有文件路径做只读存在性核验（新增文件显式标注 `[新建]`），并围绕变更符号、接口或行为契约搜索测试与夹具目录，将全部受影响断言文件提前划入对应切片；多切片涉及前端样式或跨模块契约依赖时，向全部并行工位 `brief` 强制内联「跨切片共享 CSS Token、公共类名归属层（`@layer`）与共享接口签名表」，明确单一所有权，严禁不同切片各自重定义同一组件类名。
- **拉起编队**：拆出 2~3 个互斥文件切片派给 `workspace:"share"` 编码工位（默认模型 `Helium High`）；满足下表门槛时按需加挂 1 名原生 `monitor`（加载内置 `swarm_monitor` 技能）。
- **路径与越界禁令**：主控在 `brief` 引用外部产物路径（如 `Spec: <abs_path>`）一律传绝对路径；在全部 `workspace:"share"` 与 `workspace:"branch"` 工位（含 `integrator` 与返工工位）`brief` 顶部置顶首轮绝对路径禁令——严禁将相对路径直接传入 `read_file`、`edit_file`、`write_file`，须先经 `Active Workspaces` 或 `pwd` 获取自身工作树绝对路径再拼接；独占文件列表统一写为 `<WORKTREE>/...` 前缀而非裸相对路径；工位仅改独占文件（严禁修改 `docs/adr/`、`GLOSSARY.md`、`DESIGN.md` 等公共文档）。
- **横向直连与交付闭环**：编码工位间可在共享板面直接 `@对方` 对齐实现细节并以 `#seq` 引用留痕，但涉及越界改文件或变更已锁定契约/规范时严禁私下互授写权，必须立即 `@coordinator` 上报裁决；启动耗时后台测试或构建时若有 `monitor` 须先在板面留一句状态说明，随后直接结束回合静默等待系统通知（无需 `swarm_wait`，严禁用 `manage_task` 循环轮询），定向测试失败修补后先复跑该定向用例转绿再跑全量回归；验证全绿后本地提交、经 `git rev-parse HEAD` 原样复制完整 40 位 SHA 并发 `@coordinator [done]` 回报分支、完整 SHA、改动文件、命令与退出码，严禁未提交或未回报就停在 `waiting`。

#### 2. 主控入库闸与联调合流（休眠保上下文）

- **巡检静待**：并行期间主控经 `swarm{action:"status"}` 巡检时，注意 `waiting` 同时涵盖工位挂起等待后台异步命令完成的情形；工作树脏且未超时先静待其后台测试结束回报，避免因同伴刚完工而误打断测试中的工位。
- **入库闸核验与巡检退场**：开发切片回报后，主控逐个核验开发工位 `git status --porcelain` 为空，一律执行 `git -C <worker_worktree> rev-parse HEAD`（或解析工位分支 ref）获取权威 `<worker_sha>`（勿轻信消息正文抄写的提交号），并确认 `git diff --name-status <split_base_sha>..<worker_sha>` 零越界。全部并行切片通过入库闸转入单 `integrator` 合流，或编队进入配额暂停期时，主控立即提前 `kill` 只读无状态的 `monitor`（避免单线期反复空转与滞后误报）。
- **独立合流集成**：从 `feat/<主题>` 拉起 1 名 `integrator`（`workspace:"share"`，默认模型 `Neon High`），传入 `split_base_sha`、全部权威 `<worker_sha>`、锁定规范、验收命令、待落盘候选公共文档与跨模块端到端测试任务，并在 `brief` 中内联定向测试前置约束（单测或 E2E 出现局部失败后，修改完毕先单独重跑失败的单个测试文件直至转绿，严禁每改一处就重跑全量 E2E，全部单点转绿后再跑一次最终全量回归）。`integrator` 采用真实 `git merge`（严禁 squash 或 cherry-pick 破坏祖先链）合入各开发提交，遇冲突或接口疑点直接 `@原编码工位` 确认或请其补提交，单写者落盘公共文档并实跑全量验证后本地提交回报 `@coordinator [done]`。
- **快进落库且暂不销毁**：主控核验 `integrator` 净树并经 `git -C <integrator_worktree> rev-parse HEAD`（或解析工位分支 ref）获取权威 `<integrator_sha>`，对 `feat/<主题>` 执行单次零冲突 `git merge --ff-only <integrator_sha>` 并用 `git log` 确认落库。落库后全部开发工位与 `integrator` 保持休眠待命，终审通过前严禁提前 `kill`。

#### 3. 从零盲审与放行/熔断闸

- **隔离进场**：编码与合流期严禁放审查员进场；合流入库并记录当前 `HEAD` 后，从零新建只读 `reviewer`（`workspace:"inherit"`，严禁 `fork` 主控），传入目标范围、锁定规范、项目 `VERIFICATION.md`（路径或锁定条款，如有）与用户豁免项；仅认现场运行、真实 diff 与时间线截图。
- **按需多视角汇总**：达到下表门槛时并行拉起 2~3 名只读审查员分工核验；各审查员独立回报证据与建议归属，由主控守**放行/熔断闸**统一去重合并为单一编号 P1/P2 清单再分派返工，严禁多名审查员各自向同一工位下发冲突改令。审查结束后核验 `git status --porcelain` 为空且 `HEAD` 未变化。

#### 4. 按归属热返工、熔断与终场统一清场

- **极小单点豁免**：命中阻断 P1 时，主控仅允许就地处理「单文件、原因明确、几行即可改完且无需翻查大报错日志」的极小单点微调并提交复验；凡涉及 2 个及以上文件、排查报错日志或逻辑与测试改写的返工，一律在 swarm 内闭环。
- **优先热返工与冷启动兜底**：单模块内部 P1 优先唤醒休眠中的原编码工位，令其先执行 `git merge --ff-only <current_head>` 同步最新集成分支再原地热改提交；跨模块联调或端到端测试 P1 优先唤醒休眠中的热 `integrator` 原地修复提交；若原工位连续同错、思路严重偏题或因历史分叉无法快进，立即销毁并从最新 `HEAD` 起新命名 `workspace:"share"` 修复工位（默认模型 `Helium High`）冷启动兜底；主控在全部返工 `brief` 内联定向测试前置约束（局部失败修改后先单独重跑失败的单个测试文件转绿，严禁每改一处就重跑全量 E2E，全部单点转绿后再跑最终全量回归）。
- **复审、熔断与终场清场**：返工提交同样须经主控入库闸核验权威 SHA 并快进合入 `feat/<主题>` 后复审；满 2~3 轮或连续两轮同错即熔断交人工裁决。终审通过后主控统一 `kill` 全部开发工位、`integrator`、审查员与任何未退场的 `monitor`，再经 `swarm{action:"status"}` 核查清理可能遗留的孤儿小助手（`kill` 父工位不会级联销毁其自拉小助手）。

#### 路线 B 按需增强触发门槛

| 能力 | 触发门槛与执行约束 |
| --- | --- |
| 多视角并行审查 | 仅改动横跨前后端、含 Web/3D 界面或高风险安全面时，从零起 2~3 名只读审查员分工核验并由主控去重汇总；普通多模块保持 1 名审查员 |
| 工位自拉只读小助手 | 编码工位或 `integrator` 需只读查资料或跨文件核对时按需拉起（`workspace:"inherit"`，严禁写盘），须在回报 `[done]` 前自行 `kill` |
| 原生 `swarm_monitor` | 仅并发写盘工位 >= 3 名的多切片并行写盘阶段按需加挂 1 名 `monitor`；存在 `monitor` 时长耗时后台测试前先在板面留状态说明；并行切片全部通过入库闸转入单 `integrator` 合流或进入配额暂停期时，主控立即提前 `kill` `monitor` |
| 配额切模与 `stopped` 复活 | 无门槛全程常驻；成员遇配额耗尽待其 `waiting` 后调 `swarm{action:"model", name, model}` 保留会话原地切模，严禁 `kill` 重建；`stopped` 成员用 `@name` 唤醒续跑 |

### 模型、端口与交付规则

| 维度 | 约束 |
| --- | --- |
| 模型选择 | 只读摸底子代理 `research` 默认选用 `Gemini Helium (Medium)`；路线 B 工位自拉只读小助手与原生 `monitor` 默认选用 `Helium Medium`；路线 B 普通编码工位与 P1 返工修复工位默认选用 `Helium High`，合流集成工位 `integrator` 默认选用 `Neon High`（`/swarm` 派发与切模前先调 `swarm{action:"models"}` 核对精确标识，无精确匹配时停下确认）；审查员（含多视角并行审查）与审查子代理默认省略 `model` 继承主会话模型；配额耗尽原地切模优先回退主会话可用模型或用户指定模型 |
| 端口与进程 | 并发切片须起服时在 `brief` 分配互不重叠端口与独立浏览器会话名，同命令退出前清理子进程，禁用裸后台 `&`；审查阶段单线程运行 |
| 工作树卫生 | 运行 Python 测试附带 `PYTHONDONTWRITEBYTECODE=1`，交付前清理 `__pycache__` 等未跟踪临时产物，确保 `git status --porcelain` 为空 |
| 分支与交接 | 有 Git 仓库默认停在 `feat/<主题>` 待抽检，验收通过后交由 `/agy-dev:swarm-ship` 完成合主干、PR 交接或发版；无 Git 原型在交付摘要末尾附三行「选了啥 / 毙了啥 / 为啥」 |
| 复盘衔接 | 发生返工、命令报错或阻塞时，交付末尾打印当前主会话 ID 与子工位/子代理 ID 列表并提示 `/agy-dev:swarm-retro`；顺风零卡点时省略 |

## On-Demand References

- 进入路线 B（多模块原生 `/swarm` 群体协作）前，先读 `references/swarm-collaboration.md` 执行板面通信、热返工同步、多视角去重、小助手回收与韧性切模细则。
- 涉及后端、状态机、API、持久化或 Web/3D 界面改动时，先向审查子代理或 `reviewer` 的 `brief` 传入 `references/fault-checklist.md` 绝对路径并要求先读再审。

## Gotchas

- 单模块直改后必须先本地提交锁定 `HEAD` 再派审，脏树派审无法通过 `git status` 检测静默改码。
- 单模块审查必须使用可运行命令与浏览器的干净子代理，避免无壳沙盒代理跳过真实验证。
- `kill` 会永久销毁 `share` 工作区且不会级联销毁父工位自拉小助手，全部编码工位与 `integrator` 必须待终审通过后再统一 `kill`，并经 `swarm{action:"status"}` 扫除残留孤儿小助手；无状态只读 `monitor` 则在并行切片通过入库闸进入单 `integrator` 合流或配额暂停期时提前 `kill`。
- 主控严禁直接承接合流后跨模块端到端排错、公共文档批量编写或涉及 2 个及以上文件的 P1 返工，统一交由热 `integrator`、原编码工位或兜底冷启动 `share` 修复工位在独立工作区内闭环。
- 路线 B 放开横向直连仅限实现细节沟通；扩权改同伴文件或改锁定契约须立即 `@coordinator`，多视角审查结果须经主控去重合并后再唤醒责任工位。
- 路线 B 冻结独占文件切片前，须先核实全部既有路径在磁盘存在并检索测试与夹具目录，避免工位中途撞上拼错文件名或漏列测试文件而被迫扩权。
- 路线 B 编码工位 `brief` 须明示交付闭环，主控合流前一律以工位工作树 `rev-parse HEAD` 或分支 ref 为准，勿直接采用消息正文抄写的 SHA。
- 派发 `workspace:"share"` 或 `workspace:"branch"` 工位时，外部产物路径（如 `Spec: <abs_path>`）一律传绝对路径，将首轮绝对路径禁令置顶写在 `brief` 顶部，并将独占文件列表写为 `<WORKTREE>/...` 前缀而非裸相对路径，避免工位首轮照抄相对路径触发权限报错。
- `swarm{action:"status"}` 的 `waiting` 也包含工位静默等待后台异步命令完成的情形，主控切勿仅因同伴刚完工且看到另一工位呈 `waiting` 与脏树就立即发消息打断。
- 路线 B 编码工位、`integrator` 与返工工位启动耗时后台测试或构建后直接结束回合静默等系统通知（无需调 `swarm_wait`，禁止用 `manage_task` 轮询），并在 `integrator` 与返工 `brief` 显式内联定向测试前置约束（局部失败修改后先单独重跑失败的单个测试文件转绿，严禁每改一处就重跑全量 E2E，全部单点转绿后再跑最终全量回归）。
