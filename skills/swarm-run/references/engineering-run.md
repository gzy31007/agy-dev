# swarm-run · 研发执行与独立代码盲审透镜

适用于代码、架构、配置、构建与测试改动任务。
覆盖仓库规范快扫、动态 `run_workflow` 广度摸底、路线 A（单模块直改）、路线 B（原生 `/swarm` 多模块编排入口）、多视角盲审汇总与审后增补闸门。

## 1. 仓库规范快扫与分支基线

1. **契约与规范锁定**：若上下文含 `Spec: <ref>`（8 位 ID、slug、`<短码>/<slug>`、UUID 或路径），先运行 `scripts/resolve_spec.py --ref <ref>` 定位主 Spec 并直读主 Spec 及全部 `details/*.md` 细化附页，信任上游契约并仅对既有文件路径与受影响测试做轻量存在性核验；若返回 `unresolved_questions`、`unresolved_todos` 或 `draft_details` 告警，开跑前先提示确认。无前置 spec 时快扫 `VERIFICATION.md`、`DESIGN.md`、`CODING_STANDARDS.md`、`GLOSSARY.md`、`docs/adr/*.md`、目标目录 `AGENTS.md` 与 `.agents/rules/*.md`（缺省静默跳过）。
2. **路线与要素透传**：锁定条款作阻断项，未锁定主观润色归非阻塞建议。上游已定实现路线、复用方案或 Prototype 路径与保留要素一并内联进编码与审查 `brief`；编码须按项目规范重写而避免照搬草稿代码，审查按锁定要素核对还原度。
3. **广度只读摸底**：跨波次切分或无契约直入且需多文件摸底时，现场拼装动态 `run_workflow` 短脚本（带 `with_budget`），并行调用 `agy-scout`（仅具备 `[read_file, search_web]`，无目录列举或命令行工具）。探索陌生目录或外部仓库前，由主控按完整模块或技能包目录一次性列齐关键文件路径清单传入 `brief`（避免手选遗漏核心入口文件导致多轮补读）；多路并行派单须显式划清互斥文件边界以防跨路重读，总行数极少（如不足百行）的短规范文档直接并入相邻侦察或主会话单轮直读，不单独拆子代理；仅要求返回「文件路径、关键接口/符号与受影响测试」精简清单：

```python
async def scout(scope):
    return await parallel(targets, lambda t: agent(
        f"只读摸底 {t}：仅返回文件路径、关键接口/符号与受影响测试清单。",
        schema={"type": "string"},
        role=f"Scout {t}",
        type_name="agy-scout",
        model="flash",
    ))

notes = await with_budget(scout, max_agents=4, max_seconds=240)
for item in notes: log(item)
```

4. **Git 分支基线**：存在 Git 仓库时，新建 `feat/<主题>` 前先核对当前是否位于默认主干（如 `main`/`master`）；若停留在未合入主干的旧特性分支，先停下请用户确认是「切回主干干净开枝」还是「有意基于当前分支叠枝」。确认基线后切出独立集成分支 `feat/<主题>` 并记录 `split_base_sha`；无 Git 临时目录原地推进。仅在分支基线存疑、存量高风险改动边界存疑或指定模型无精确匹配时停下确认，其余默认直跑。
5. **长任务断点与跨会话续跑**：多模块或长耗时交付若逼近配额阈值或需跨干净新会话接力，主控先在会话草稿目录 `<appData>/brain/<conversation-id>/scratch/checkpoint.md` 落盘轻量断点（第 1 行必写 `<!-- agy-source-sessions: <uuid1>[,<uuid2>...] -->`，将上游契约/断点 UUID 与当前会话 UUID 去重保序累加；正文内嵌所属 `Spec: <8位id>`、当前分支、锁定基线 SHA、已完成与待办切片、下一步定向验收命令），严禁污染目标仓库；回复末尾仅单行输出 `Spec: <8位短码>/checkpoint`，新会话续跑时经 `scripts/resolve_spec.py` 定位直读，并在终审通过后把上游断点 UUID 经 `--extra-sessions` 一并签回主 Spec。

## 2. 路线 A：单文件或强耦合单模块

1. **主会话直改与测试分层**：直接完成编码与真实运行验证，在汇报中说明跳过多编码工位的原因。主控直改、验收后单点微调与追增改动统一遵循「定向先于全量」：修改后先单跑受影响或失败的定向用例直至全部转绿，确认无后续代码待改后再跑全量回归；面对外部 PR 或高风险多视角首轮盲审时，先跑快门禁与受影响定向单测/E2E 即锁基线派审，待 P1 阻断项清零进入终审基线后再跑耗时数分钟的全量 E2E 回归。
2. **锁定派审基线**：有 Git 仓库时先在 `feat/<主题>` 提交一次本地变更并记录 `HEAD` SHA（无 Git 目录记录目标文件校验指纹）；若契约或 `/agy-dev:grilling` 摘要含已确认的候选 `docs/adr/NNN-*.md` 或 `GLOSSARY.md` 更新，在此次提交一并落盘。纯文案或一两行拼写微调豁免独立审查。
3. **派发独立盲审**：默认调用 1 名干净、具备命令执行权限的 `agy-code-reviewer`（`[read_file, run_command, manage_task]`，严禁写盘，跳过无壳沙盒代理），传入起止版本 SHA、改动文件清单、锁定规范、项目 `VERIFICATION.md`、用户豁免项及只读约束，要求先看 `git diff --stat` 再按单文件窄上下文分段查看或直读改动文件（严禁多目录打包拉大 `git diff` 或对已整读文件重拉整份 diff）；若审校范围涉及评测或统计报告，一并给出原始 JSON 数据路径与关键字段概要；涉及后端、状态机、API、持久化或 Web/3D 界面时传入 `references/fault-checklist.md` 绝对路径并要求先读再审。若改动横跨多高风险维度，按第 4 节范式并行盲审。
4. **审后零篡改核验**：核验 `git status --porcelain` 为空且 `git rev-parse HEAD` 等于派审前 SHA（无 Git 目录复核文件指纹一致）。

## 3. 路线 B：多模块可并行切片（原生 `/swarm`）

面向 2~5 人研发并行小队，详细板面通信、共享工作树禁令、入库闸、独立 `integrator` 真实合并、热返工、孤儿清理与配额切模细则见 `references/swarm-collaboration.md`（进入路线 B 前必读）：

1. **切片冻结与编队开局**：冻结 2~3 个互斥文件切片前核验既有路径真实存在（新增标 `[新建]`），搜齐关联测试与夹具划入对应切片，并向全部并行 `brief` 内联共享接口签名、CSS Token 与公共类名单一所有权及工作树绝对路径禁令；涉及前端动效或布局改动时，一并在编码 `brief` 显式内联关键性能底线与高负载压测门槛。按需维护 `swarm_pane` 进度与截图（全部落工位会话目录，零仓内临时产物）。
2. **入库闸与独立合流**：各切片经「定向全绿后全量回归」本地提交回报后，主控以 `git -C <worker_worktree> rev-parse HEAD` 核验权威 SHA 与零越界，再由 `integrator` 真实 `git merge` 合流并快进落入 `feat/<主题>`。
3. **休眠保上下文**：终审全员通过前保留全部开发工位与 `integrator` 休眠待命，严禁提前 `kill`；具体返工路由、熔断与清场按 `references/swarm-collaboration.md` 执行。

## 4. 从零盲审、全员放行闸与审后增补复审

编码与合流期严禁放审查员进场；合流入库锁定 `HEAD` 后开展独立盲审（只读禁改盘、严禁 `fork` 主控，仅认现场运行、真实 diff 与时间线截图）。

- **普通改动**：调用 1 名干净 `agy-code-reviewer` 核验真实运行、`VERIFICATION.md` 冒烟路径与锁定规范。
- **多视角并发盲审**（横跨前后端、含 Web/3D 界面或高风险安全面时启用）：优先用动态 `run_workflow`（带 `with_budget`，最多 3 名并发、超时最高 1 小时、不设 `max_tokens`）并行调用 2~3 个 `agy-code-reviewer` 分视角审查，派单中须为每视角划定**排他审计范围**（明确各自负责的文件与门禁，严禁重审邻视角文件或扫描仓外目录；非测试视角勿通读测试视角负责的整个测试目录，二审热修复审在 `brief` 中显式传入 `<prev_reviewed_sha>..HEAD` 增量范围；涉及前端动效或布局性能时，禁止把「性能规范审计」与「真实浏览器运行」硬拆成互不触碰的排他视角，须在同一真浏览器下验证高密度动态过程），由主控去重合并为单一编号 P1/P2 清单再派返工；需板面互动或保留时间线截图时按 `references/swarm-collaboration.md` 起只读审查员：

```python
angles = [
    "契约与测试视角：排他负责指定测试与契约文件；先看 git diff --stat 再按单文件核验改动、验收命令、VERIFICATION.md 核心路径与断言强度。",
    "安全与状态边界视角：排他负责指定核心源码；先读 references/fault-checklist.md 核查鉴权、入参校验、并发状态与异常回滚，勿重跑邻视角套件。",
]

async def review(scope):
    return await parallel(angles, lambda a: agent(
        f"{a}\n目标基线：{head_sha}；只读禁止写盘，返回带文件行号的 P1/P2 问题与建议归属。",
        schema={"type": "string"},
        role=a.split("：", 1)[0],
        type_name="agy-code-reviewer",
    ))

reports = await with_budget(review, max_agents=3, max_seconds=3600)
for item in reports: log(item)
```

- **全员 PASS 放行闸**：派出多名审查员时，主控必须等待**全部已派审查员**均针对**同一最新 `HEAD` SHA** 返回 `PASS` 后方可清场与放行；当审查工具输出因过长被截断落盘时，无论预览是否出现 `PASS`，主控在放行、汇总或回签前必须用 `read_file` 读完落盘全文以核对每一视角的终裁与 P2 意见；只要仍有任一审查员在运行或仅审查过旧 SHA，严禁提前 `kill` 开发工位或宣告交付完成。严禁多名审查员各自向同一工位下发冲突改令。
- **热修轮收敛与同源核查**：多视角局部打回时，热修轮仅闭环被打回的 P1 阻断项，冻结已 `PASS` 视角的高风险非阻塞 P2（存储、清理、状态机等），严禁顺手夹带改码；修复 P1 时横向核查同链路或同状态机兄弟路径；跨审查域返工分提交落盘，或在提交说明写全全部改动域。
- **审后追增与热修增量复审**：终审 `PASS` 之后若继续追增功能或热修，除 1~2 处纯错别字/措辞微调外，凡触及 **3 个及以上文件**、改动数据模型/核心接口/权限安全边界，或新增/修改核心行为规则、技能与角色指令、校验与测试逻辑（哪怕仅 1~2 个文件），必须重新提交锁定新 `HEAD` 并补跑一轮增量 `agy-code-reviewer` 盲审（仅核查 `<prev_reviewed_sha>..HEAD` 增量差异与受影响回归），严禁带着未审实质改动直接交付发版。
- **审后零篡改、代理回收与看图卫生**：每轮审查结束核验 `git status --porcelain` 为空且 `HEAD` 未变，并立即回收本轮独立盲审子代理，避免跨轮次堆积孤儿代理；长会话核查多张实机验收截图时，优先委派轻量只读子代理返回文字结论或改用中低分辨率，避免高分辨率多图冲击缓存命中率。

## 5. 路线 B 按需增强触发门槛

| 能力 | 触发门槛与执行约束 |
| --- | --- |
| 多视角并行审查 | 仅横跨前后端、含 Web/3D 界面或高风险安全面时并发 2~3 视角并由主控去重汇总；普通多模块保持 1 名审查员 |
| 工位自拉只读小助手 | 工位需跨文件检索或核对时按需拉起（`workspace:"inherit"`，选轻量档模型，严禁写盘），回报 `[done]` 前自行 `kill` |
| 原生 `swarm_monitor` | 仅当并发写盘工位超过 3 名（`>= 4`）时按需加挂 1 名（轻量档）；不超过 3 名及单排查、单修复串行任务默认不挂常驻 `monitor`，转入单 `integrator` 或配额暂停期即提前 `kill` |
| 配额切模与 `stopped` 复活 | 全程常驻；遇配额耗尽待 `waiting` 后原地切模，严禁 `kill` 重建；`stopped` 成员 `@name` 唤醒续跑 |

## 6. 模型、端口、卫生与交付规则

| 维度 | 约束 |
| --- | --- |
| 模型分层选择 | `/swarm` 派发与切模前先调 `swarm{action:"models"}` 核对当前可用精确标识（无匹配停下确认）。只读摸底 `agy-scout`、`monitor` 与只读小助手选轻量档（动态 workflow 轻任务可用 `model="flash"`）；编码、返工与 `integrator` 选主力高能力档；审查员与 `agy-code-reviewer` 默认省略 `model` 继承主会话模型 |
| 端口与进程 | 并发切片须起服时在 `brief` 分配互不重叠端口与独立浏览器会话名，同命令退出前清理子进程，禁用裸后台 `&`；审查阶段单线程运行 |
| 工作树卫生 | 运行 Python 测试附带 `PYTHONDONTWRITEBYTECODE=1`，交付前清理 `__pycache__` 等未跟踪临时产物，确保 `git status --porcelain` 为空 |
| 分支与发版交接 | 有 Git 仓库默认停在 `feat/<主题>` 待抽检；若本轮携带 Spec，终审全员通过后由主会话调 `scripts/resolve_spec.py --ref <id> --record --stage run --branch <分支> --reviewed-sha <8位SHA> --note "<实跑证据与精华>"` 回签底部交接区（严禁改写人类正文）。交付末尾单行输出 `Reviewed: <8位SHA>`（带 Spec 同时输出 `Spec: <8位id>` 供 `/agy-dev:swarm-ship Spec: <8位id>` 自动接棒）；存在未审实质改动时严禁引导直连 ship；即使用户口头要求「ship / 合入 / 发版」，一律交 `/agy-dev:swarm-ship` 走机械预检，无 Git 原型末尾附三行「选了啥 / 毙了啥 / 为啥」 |
| 复盘衔接 | 发生返工、报错或阻塞时，带 Spec 提示在新会话运行 `/agy-dev:swarm-retro Spec: <8位id>`，无 Spec 时仅单行输出 `Retro: <8位短码>` 并提示运行 `/agy-dev:swarm-retro`；零卡点省略 |

## 7. 工程执行易错点

- 单模块直改必须先本地提交锁定 `HEAD` 再派审，脏树派审无法检测静默改码。
- 多视角审查必须逐一收齐全部已派审查员对最新 `HEAD` 的 `PASS` 后再清场；审后追增除纯错别字微调外，凡触及 `>= 3` 文件、核心接口/安全边界，或修改核心行为规则/技能指令/校验测试（哪怕 1~2 个文件）均须补跑增量盲审。
- 主控严禁直接承接合流后跨模块排错、公共文档批量编写或涉及 2 个及以上文件的 P1 返工（极小单点豁免边界见 `references/swarm-collaboration.md`）。
- 派发 `agy-scout` 探索陌生目录或外部仓库前，须由主控先一次性枚举关键文件路径清单传入 `brief`，避免无列目录工具的只读角色盲猜路径。
- 主控与全部工位统一执行「定向用例全绿且无代码待改，再跑全量回归」，避免反复拉起冗长全量套件空耗时间与额度。
