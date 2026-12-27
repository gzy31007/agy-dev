# swarm-collaboration · 路线 B 原生 `/swarm` 群体协作手册

配合 `references/engineering-run.md` 路线 B（2~5 人研发并行小队）按需加载，定义板面通信、工作树路径禁令、入库闸、真实合并、热返工、孤儿清理与配额切模的唯一细则源。

## 1. 切片开局、路径禁令与板面通信

- **工作树绝对路径禁令**：主控引用外部产物（如 `Spec: <abs_path>`）一律传绝对路径。在全部 `workspace:"share"` 与 `workspace:"branch"` 工位（含 `integrator` 与返工工位）`brief` 顶部置顶禁令：严禁向 `read_file`/`edit_file`/`write_file` 传相对路径，先经 `Active Workspaces` 或 `pwd` 获取自身工作树绝对路径再拼接；独占文件清单写为 `<WORKTREE>/...` 前缀；严禁改写 `docs/adr/`、`GLOSSARY.md`、`DESIGN.md` 等公共文档。
- **共享契约单一所有权与跨波次导出摘要**：涉前端样式或跨模块契约依赖时，向全部并行 `brief` 强制内联共享 CSS Token、公共类名归属层（`@layer`）与共享接口签名表，锁定唯一写者，严禁重复定义同一类名。存在前置依赖波次时，上游工位在 `[done]` 回报中附带新增模块的核心导出符号与数据结构简表供下游复用。
- **缺 MCP 时的检索回退**：Swarm 工位未挂载快速检索或大纲 MCP 时，优先使用环境已装检索 CLI（如 `agy-fast-mcp --cli outline/search/check`）；未安装时改用限定目录检索与 `git diff --stat` 控制输出，替代裸全仓 `grep` 与全量 `git diff`。
- **板面通信与防无关唤醒**：
  - `post_message`、`read_board` 与 `swarm_wait` 在首次 `swarm add` 后的下一轮自动挂载；仅需对方立即回复或行动时 `@对方`，严禁把无关成员当抄送唤醒；跨消息统一用 `#seq` 引用。
  - 调用 `read_board` 传入上次已读最大序号作 `since` 一次性批量拉取增量消息，避免逐条串行拉板；超约 3 KB 的诊断单或长汇报先写入会话草稿目录 Markdown 文件，看板仅贴精炼摘要与绝对路径以防 `read_board` 截断溢盘。
  - 工位发出 `@coordinator [done]` 回报（含分支、由 `git rev-parse HEAD` 原样复制的 40 位 SHA、改动文件、最后一次验证命令与退出码 `0`，严禁忽略末次测试失败直接提交）后，保持 `mentions_only: true` 静默休眠待命，杜绝被无关消息反复惊醒。
  - 编队工位启动耗时后台测试后直接结束回合静默等通知，禁用 `swarm_wait` 与 `manage_task` 轮询；存在 `monitor` 时，工位启动预计超 2 分钟的测试或主控派发独立子代理审查前，均先在板面留一句短状态说明以防停滞误报。

## 2. 两道主控闸口与双防打架护栏

| 机制 | 责任方 | 硬性约束 |
| --- | --- | --- |
| 防打架护栏 1（扩权升级） | 全部编码工位 | 横向直连仅限对齐实现细节、字段命名与调用方式；涉跨切片改同伴文件或变更锁定契约时严禁私下互授写权，立即 `@coordinator` 上报裁决 |
| 入库闸 | 主控 | `status` 中的 `waiting` 亦涵盖静待异步测试，工作树脏且未超时先静待；切片回报后逐一核验 `git status --porcelain` 为空、执行 `git -C <worker_worktree> rev-parse HEAD` 取权威 SHA（勿信消息抄写）、核对 `git diff --name-status <split_base_sha>..<worker_sha>` 零越界，并确认 `[done]` 末次验证退出码为 `0` 无遗留失败 |
| 放行/熔断闸与护栏 2（多审汇总） | 主控 | 编码与合流期严禁放审查员进场；多视角审查须等全部已派审查员对最新 `HEAD` 回报完毕并去重合并为单一 P1/P2 清单后再派返工或放行，严禁多名审查员向同一工位下发冲突改令；满 2~3 轮或连续两轮同错即熔断交人工裁决 |

## 3. 真实合并、休眠保上下文与热返工

1. **`integrator` 真实合并与定向验证**：从 `feat/<主题>` 拉起独立 `workspace:"share"` 的 `integrator`（主力高能力档），传入 `split_base_sha`、全部权威 `<worker_sha>`、锁定规范、验收命令与待落盘候选公共文档。使用真实 `git merge` 依次合入（严禁 `squash` 或 `cherry-pick`），遇冲突或疑点 `@原编码工位` 确认或补交，单写者落盘公共文档与跨模块 E2E。若切片无冲突合入、`integrator` 未改动该侧源码且原切片工位在当前基线回报全量回归通过，`integrator` 仅跑跨模块联调、定向回归与冒烟/E2E，跳过双倍重跑长耗时全量单测；遇冲突或局部失败修补后先单跑失败测试文件转绿，确认无代码待改后再跑最终全量回归。
2. **快进落库与休眠待命**：主控核验 `integrator` 净树与权威 `<integrator_sha>` 后，对 `feat/<主题>` 执行单次 `git merge --ff-only <integrator_sha>` 并经 `git log` 确认落库。全部开发工位与 `integrator` 保持 `waiting` 休眠，终审全员 `PASS` 前严禁提前 `kill`。
3. **极小单点豁免与热返工路由**：
   - 仅「单文件、原因明确、几行即可改完且无需翻查大报错日志」的极小单点 P1 允许主控就地修补并提交复验；涉及 2 个及以上文件、排查报错日志或逻辑与测试改写的返工一律在 swarm 内闭环。
   - 单模块内部 P1 唤醒休眠原编码工位（先 `git merge --ff-only <current_head>` 再原地热改）；跨模块联调或 E2E P1 唤醒休眠热 `integrator` 原地修复；返工 `brief` 均须内联定向测试前置约束。
   - 原工位连续同错、严重偏题或历史分叉导致快进失败时，立即 `kill` 原工位并从最新 `HEAD` 起新命名 `workspace:"share"` 修复工位冷启动兜底。

## 4. 交互式 `/swarm` 多视角盲审备选

默认首选 `references/engineering-run.md` 第 4 节的动态 `run_workflow` 并行调用 `agy-code-reviewer`。仅需板面实时互动或留存时间线目视截图时，从零新建 2~3 名只读审查员（`workspace:"inherit"`，严禁 `fork` 主控，省略 `model` 继承主会话模型），按正确性与契约、安全与状态边界（加载 `references/fault-checklist.md`）、界面动态核验（含 Web/3D 时按 `swarm_pane` 回传 `Screenshot: <abs_path> | <说明>`）分片审查。

## 5. 小助手自毁、巡检退场与终场扫孤儿

- **自拉只读小助手**：工位跨文件检索或核对调用方时可自拉 1 名只读小助手（`workspace:"inherit"`，轻量档，严禁改盘），发 `@coordinator [done]` 前由父工位自行 `kill`。
- **巡检门槛与提前退场**：仅当并发写盘工位 `>= 4` 时按需加挂 1 名 `monitor`（加载 `swarm_monitor`），单排查或单修复串行任务严禁加挂；启用了 `monitor` 时，主控派发独立子代理审查前须在看板补一句短状态说明防停滞误报，全部并行切片过入库闸转入单 `integrator` 合流或编队进入配额暂停期时，主控立即提前 `kill` 无状态 `monitor`。
- **终场扫孤儿**：宿主 `kill` 父工位不会级联销毁其自拉小助手。待全部已派审查员对最新 `HEAD` 均回报 `PASS` 后，主控统一 `kill` 全部开发工位、`integrator`、审查员与未退场 `monitor`，再经 `swarm{action:"status"}` 逐一清理遗留孤儿小助手。

## 6. 配额耗尽原地切模与 `stopped` 复活

- **严禁 `kill` 重建**：任意成员遇配额耗尽、限流或低配额失败时原地切模以保留工作树与上下文进度。先调 `swarm{action:"models"}` 核对精确标识，待目标成员进入 `waiting`（或 `stopped`）后调用 `swarm{action:"model", name:"<worker>", model:"<target_model>"}` 保留会话原地切换并简述原因。
- **`stopped` 成员复活**：宿主或会话重启导致成员呈 `stopped` 时，直接在板面 `@<name>` 即可原地唤醒续跑。
