# swarm-run · 研发执行与独立代码盲审透镜

适用于代码、架构、配置、构建与测试改动任务。
覆盖仓库规范快扫、动态 `run_workflow` 广度摸底、路线 A（单模块直改+独立盲审）、路线 B（原生 `/swarm` 多模块并行协作）与多视角代码盲审汇总。

## 1. 仓库规范快扫与分支基线

1. **契约与规范锁定**：若上下文含 `Spec: <path>`，直读目标、豁免项、锁定规范与验收命令，信任上游契约并仅对既有文件路径与受影响测试做轻量存在性核验。无前置 spec 时快扫 `VERIFICATION.md`、`DESIGN.md`、`CODING_STANDARDS.md`、`GLOSSARY.md`、`docs/adr/*.md`、目标目录 `AGENTS.md` 与 `.agents/rules/*.md`（缺省静默跳过）。
2. **路线与要素透传**：锁定条款作阻断项，未锁定主观润色归非阻塞建议。上游已定实现路线、复用方案或 Prototype 路径与保留要素一并内联进编码与审查 `brief`；编码须按项目规范重写而避免照搬草稿代码，审查按锁定要素核对还原度。
3. **广度只读摸底**：跨波次切分或无契约直入且需多文件摸底时，现场拼装动态 `run_workflow` 短脚本（带 `with_budget`），并行调用 `agy-scout`（仅具备 `[read_file, search_web]`，无目录列举或命令行工具）。探索陌生目录或外部仓库前，由主控先一次性枚举关键文件路径清单并传入 `brief`，仅要求返回「文件路径、关键接口/符号与受影响测试」精简清单：

```python
async def scout(scope):
    return await parallel(targets, lambda t: agent(
        f"只读摸底 {t}：仅返回文件路径、关键接口/符号与受影响测试清单。",
        schema={"type": "string"},
        role=f"Scout {t}",
        type_name="agy-scout",
        model="flash",
    ))

notes = await with_budget(scout, max_tokens=200_000, max_agents=4, max_seconds=240)
for item in notes: log(item)
```

4. **Git 分支基线**：存在 Git 仓库时，新建 `feat/<主题>` 前先核对当前是否位于默认主干（如 `main`/`master`）；若停留在未合入主干的旧特性分支，先停下请用户确认是「切回主干干净开枝」还是「有意基于当前分支叠枝」。确认基线后切出独立集成分支 `feat/<主题>` 并记录 `split_base_sha`；无 Git 临时目录原地推进。仅在分支基线存疑、存量高风险改动边界存疑或指定模型无精确匹配时停下确认，其余默认直跑。
5. **`swarm_pane` 约定**：启动多模块并行编码时，按需在对应工位 `<appData>/brain/<conversation id>/` 维护 `plan.json` 与 `Screenshot: <absolute path> | <不超过10词说明>` 时间线截图，保持仓库零临时产物写入。

## 2. 路线 A：单文件或强耦合单模块

1. **主会话直改与验证**：直接完成编码与真实运行验证，在汇报中说明跳过多编码工位的原因。主控直改、验收后单点微调与追增改动统一遵循「定向先于全量」：已知局部或单条用例失败时，修改后先单独重跑失败用例直至转绿，全部转绿后再跑全量回归。
2. **锁定派审基线**：有 Git 仓库时先在 `feat/<主题>` 提交一次本地变更并记录 `HEAD` SHA（无 Git 目录记录目标文件校验指纹）；若契约或 `/agy-dev:grilling` 摘要含已确认的候选 `docs/adr/NNN-*.md` 或 `GLOSSARY.md` 更新，在此次提交一并落盘。纯文案或一两行拼写微调豁免独立审查。
3. **派发独立盲审**：默认调用 1 名干净、具备命令执行权限的 `agy-code-reviewer`（`[read_file, run_command, manage_task]`，严禁写盘，跳过无壳沙盒代理），传入起止版本 SHA、改动文件清单、锁定规范、项目 `VERIFICATION.md`、用户豁免项及只读约束，要求先看 `git diff --stat` 再按路径分段查看或直读改动文件（严禁在派审指令中要求一次性展开全量 `git diff`）；涉及后端、状态机、API、持久化或 Web/3D 界面时传入 `references/fault-checklist.md` 绝对路径并要求先读再审。若改动横跨多高风险维度，可按第 4 节范式并行盲审。
4. **审后零篡改核验**：核验 `git status --porcelain` 为空且 `git rev-parse HEAD` 等于派审前 SHA（无 Git 目录复核文件指纹一致）。

## 3. 路线 B：多模块可并行切片（原生 `/swarm`）

进入路线 B 前先加载 `references/swarm-collaboration.md`。本路线面向 2~5 人日常功能小队，保留隔离共享工作区与从零盲审，放开板面 P2P 横向直连与休眠热返工，由主控严守**入库闸**与**放行/熔断闸**。

### 3.1 切片冻结与编队开局

- **盘面核验与共享契约锁定**：冻结独占切片前核验既有文件路径真实存在（新增标 `[新建]`），围绕变更符号与契约检索测试和夹具目录并提前划入对应切片。涉前端样式或跨模块契约依赖时，向全部并行 `brief` 强制内联「跨切片共享 CSS Token、公共类名归属层（`@layer`）与共享接口签名表」，明确单一所有权，严禁不同切片重复定义同一类名。
- **拉起编队**：拆出 2~3 个互斥文件切片派给 `workspace:"share"` 编码工位（默认 `Helium High`）；满足触发门槛时按需加挂 1 名原生 `monitor`（加载内置 `swarm_monitor` 技能）。
- **路径与越界禁令**：主控引用外部产物路径（如 `Spec: <abs_path>`）一律传绝对路径。在全部 `workspace:"share"` 与 `workspace:"branch"` 工位（含 `integrator` 与返工工位）`brief` 顶部置顶首轮绝对路径禁令——严禁向 `read_file`/`edit_file`/`write_file` 直接传入相对路径，须先经 `Active Workspaces` 或 `pwd` 获取自身工作树绝对路径再拼接；独占文件列表写为 `<WORKTREE>/...` 前缀；严禁修改 `docs/adr/`、`GLOSSARY.md`、`DESIGN.md` 等公共文档。
- **检索回退与跨波次摘要**：向全部 Swarm 工位 `brief` 写明检索与读差异纪律——若环境未挂载快速检索或大纲 MCP，优先使用环境已安装的检索 CLI（如 `agy-fast-mcp --cli outline/search/check`），未安装则改用限定目录检索与 `git diff --stat` 控制输出，替代裸全仓 `grep` 与全量 `git diff`。存在前置依赖波次时，上游工位在 `[done]` 回报中附带新增模块的核心导出符号与关键数据结构简表（或由主控提炼后注入下游 `brief`）。
- **横向直连与交付闭环**：工位间可在板面直接 `@对方` 对齐实现细节并用 `#seq` 留痕；读板面时传入上次已读最大序号作 `since` 一次性批量拉取增量（避免逐条串行读板）。涉越界改文件或变更锁定契约/规范时严禁私下互授写权，须立即 `@coordinator` 上报裁决。有 `monitor` 时启动长耗时后台测试前先在板面留状态说明，随后直接结束回合静默等通知（禁用 `swarm_wait` 与 `manage_task` 轮询）。主控与全部工位统一执行「定向先于全量」——已知局部或单条用例失败修补后先单跑该失败用例直至转绿，全部转绿后再跑全量回归；全绿后本地提交、经 `git rev-parse HEAD` 原样复制完整 40 位 SHA 并发 `@coordinator [done]` 回报分支、完整 SHA、改动文件、命令与退出码，随后保持 `mentions_only: true` 静默休眠待命。

### 3.2 主控入库闸与联调合流

- **巡检静待**：`swarm{action:"status"}` 中的 `waiting` 亦涵盖工位静待后台异步测试完成的情形；工作树脏且未超时先静待，避免因同伴刚完工误打断测试中工位。
- **入库闸核验与巡检退场**：切片回报后逐个核验 `git status --porcelain` 为空，一律执行 `git -C <worker_worktree> rev-parse HEAD`（或解析工位分支 ref）取权威 `<worker_sha>`（勿信消息抄写），核对 `git diff --name-status <split_base_sha>..<worker_sha>` 零越界。全部并行切片通过入库闸转入单 `integrator` 合流，或编队进入配额暂停期时，主控立即提前 `kill` 只读无状态 `monitor`。
- **独立合流集成**：从 `feat/<主题>` 拉起 `integrator`（`workspace:"share"`，默认 `Neon High`），传入 `split_base_sha`、全部权威 `<worker_sha>`、锁定规范、验收命令、待落盘候选公共文档、跨模块端到端测试与定向测试前置约束（局部失败修补后先单独重跑失败的单个测试文件转绿，严禁每改一处就重跑全量 E2E，全部单点转绿后再跑最终全量回归）。`integrator` 用真实 `git merge`（严禁 squash 或 cherry-pick）合入提交，遇冲突或疑点 `@原编码工位` 确认或补交，单写者落盘公共文档并验证全绿后本地提交回报 `@coordinator [done]`。核验多张实机验收截图时，避免将多张 `high` 分辨率图片直接灌入长主上下文，优先委派轻量只读子代理（或使用中低分辨率）返回文字结论。
- **快进落库且暂不销毁**：核验 `integrator` 净树与权威 `<integrator_sha>` 后，对 `feat/<主题>` 执行单次零冲突 `git merge --ff-only <integrator_sha>` 并用 `git log` 确认落库。全部开发工位与 `integrator` 保持休眠待命，终审通过前严禁提前 `kill`。

## 4. 从零盲审、多视角并发与放行/熔断闸

编码与合流期严禁放审查员进场；合流入库锁定 `HEAD` 后开展独立盲审（只读禁改盘、严禁 `fork` 主控，仅认现场运行、真实 diff 与时间线截图）。

- **普通改动**：调用 1 名干净 `agy-code-reviewer` 核验真实运行、`VERIFICATION.md` 冒烟路径与锁定规范。
- **多视角并发盲审**（横跨前后端、含 Web/3D 界面或高风险安全面时启用）：优先用动态 `run_workflow`（带 `with_budget`）并行调用 2~3 个 `agy-code-reviewer` 分视角审查，由主控去重合并为单一编号 P1/P2 清单再派返工；需在 `/swarm` 中留存截图或交互协作时，亦可按 `references/swarm-collaboration.md` 起 2~3 名只读审查员：

```python
angles = [
    "契约与测试视角：先看 git diff --stat 再按路径分段核验改动、验收命令、VERIFICATION.md 核心路径与断言强度。",
    "安全与状态边界视角：先读 references/fault-checklist.md 核查鉴权、入参校验、并发状态与异常回滚。",
]

async def review(scope):
    return await parallel(angles, lambda a: agent(
        f"{a}\n目标基线：{head_sha}；只读禁止写盘，返回带文件行号的 P1/P2 问题与建议归属。",
        schema={"type": "string"},
        role=a.split("：", 1)[0],
        type_name="agy-code-reviewer",
    ))

reports = await with_budget(review, max_tokens=400_000, max_agents=3, max_seconds=600)
for item in reports: log(item)
```

审查结束后必须核验 `git status --porcelain` 为空且 `HEAD` 未变化。严禁多名审查员各自向同一工位下发冲突改令。长会话审查员核查多张实机验收截图时，同样优先委派轻量只读子代理返回文字结论或采用中低分辨率，避免高分辨率多图冲击主力模型配额与缓存命中率。

## 5. 按归属热返工、熔断与终场清场

- **极小单点豁免**：命中阻断 P1 时，主控仅允许就地处理「单文件、原因明确、几行即可改完且无需翻查大报错日志」的极小单点微调并提交复验；涉及 2 个及以上文件、排查报错日志或逻辑与测试改写的返工一律在 swarm 内闭环。
- **优先热返工与冷启动兜底**：单模块内部 P1 优先唤醒休眠原编码工位（先 `git merge --ff-only <current_head>` 再原地热改）；跨模块联调或 E2E P1 优先唤醒休眠热 `integrator` 原地修复。原工位连续同错、严重偏题或历史分叉无法快进时，立即 `kill` 并从最新 `HEAD` 起新命名 `workspace:"share"` 修复工位（默认 `Helium High`）冷启动兜底。全部返工 `brief` 须内联定向测试前置约束。
- **复审、熔断与清场**：返工提交经入库闸核验权威 SHA 并快进落入 `feat/<主题>` 后复审；满 2~3 轮或连续两轮同错即熔断交人工裁决。终审通过后统一 `kill` 全部开发工位、`integrator`、审查员与未退场 `monitor`，再经 `swarm{action:"status"}` 核查清理遗留的孤儿小助手。

## 6. 路线 B 按需增强触发门槛

| 能力 | 触发门槛与执行约束 |
| --- | --- |
| 多视角并行审查 | 仅横跨前后端、含 Web/3D 界面或高风险安全面时并发 2~3 视角并由主控去重汇总；普通多模块保持 1 名审查员 |
| 工位自拉只读小助手 | 工位需跨文件检索或核对时按需拉起（`workspace:"inherit"`，默认 `Helium Medium`，严禁写盘），回报 `[done]` 前自行 `kill` |
| 原生 `swarm_monitor` | 仅并发写盘工位 >= 3 名时加挂 1 名（默认 `Helium Medium`）；长测试前板面报备；转入单 `integrator` 或配额暂停期时立即提前 `kill` |
| 配额切模与 `stopped` 复活 | 全程常驻；遇配额耗尽待 `waiting` 后调 `swarm{action:"model", name, model}` 原地切模，严禁 `kill` 重建；`stopped` 成员 `@name` 唤醒续跑 |

## 7. 模型、端口、卫生与交付规则

| 维度 | 约束 |
| --- | --- |
| 模型选择 | 只读摸底 `agy-scout` 与 `monitor`/只读小助手默认 `Helium Medium`（动态 workflow 轻任务可用 `model="flash"`）；编码与返工工位默认 `Helium High`，`integrator` 默认 `Neon High`（`/swarm` 派发与切模前先调 `swarm{action:"models"}` 核对精确标识，无匹配停下确认）；审查员与 `agy-code-reviewer` 默认省略 `model` 继承主会话模型 |
| 端口与进程 | 并发切片须起服时在 `brief` 分配互不重叠端口与独立浏览器会话名，同命令退出前清理子进程，禁用裸后台 `&`；审查阶段单线程运行 |
| 工作树卫生 | 运行 Python 测试附带 `PYTHONDONTWRITEBYTECODE=1`，交付前清理 `__pycache__` 等未跟踪临时产物，确保 `git status --porcelain` 为空 |
| 分支与交接 | 有 Git 仓库默认停在 `feat/<主题>` 待抽检，验收后交 `/agy-dev:swarm-ship` 合主干/PR/发版；无 Git 原型末尾附三行「选了啥 / 毙了啥 / 为啥」 |
| 复盘衔接 | 发生返工、报错或阻塞时，末尾打印主会话 ID 与子工位/子代理 ID 列表并提示 `/agy-dev:swarm-retro`；零卡点省略 |

## 8. 工程执行易错点

- 单模块直改必须先本地提交锁定 `HEAD` 再派审，脏树派审无法检测静默改码。
- `kill` 会永久销毁 `share` 工作区且不会级联销毁父工位自拉小助手，终审前保留开发工位与 `integrator`，终场必扫孤儿；无状态 `monitor` 在并行切片转单 `integrator` 或配额暂停期提前 `kill`。
- 主控严禁直接承接合流后跨模块排错、公共文档批量编写或涉及 2 个及以上文件的 P1 返工。
- 冻结独占切片前必须核验路径存在并搜测试/夹具目录，避免中途撞错文件名或漏列测试被迫扩权。
- 派发 `workspace:"share"` / `branch` 工位时置顶首轮绝对路径禁令，外部路径传绝对路径，独占列表用 `<WORKTREE>/...` 前缀；合流一律以 `git -C <worktree> rev-parse HEAD` 为准。
- 编队工位启动耗时后台测试后直接结束回合静默等通知，禁止 `swarm_wait` 或 `manage_task` 轮询；主控与全部工位（含路线 A、单点微调、`integrator` 与返工）统一遵循定向测试先于全量回归。
- 派发 `agy-scout` 探索陌生目录或外部仓库前，须由主控先一次性枚举关键文件路径清单传入 `brief`，避免无列目录工具的只读角色盲猜路径。
