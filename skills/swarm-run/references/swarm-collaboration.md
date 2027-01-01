# swarm-collaboration · 路线 B 原生 `/swarm` 群体协作手册

配合 `references/engineering-run.md` 路线 B（2~5 人研发并行小队）按需加载，定义路径禁令、板面通信、两道主控闸口、真实合并、热返工、孤儿清理与配额切模细则。

## 1. 切片开局、路径禁令与板面通信

- **工作树绝对路径禁令**：外部产物传绝对路径；所有 `workspace:"share"`/`"branch"` 工位 `brief` 置顶要求先取自身工作树绝对路径，独占文件写 `<WORKTREE>/...`，严禁改写 `docs/adr/`、`GLOSSARY.md` 等公共文档。
- **共享契约单一所有权**：并行 `brief` 内联共享接口签名、CSS Token 与 `@layer` 归属，锁定唯一写者；前置波次在 `[done]` 附新增导出符号简表供下游复用。
- **缺 MCP 时的检索回退**：Swarm 工位未挂检索 MCP 时，优先用环境检索 CLI（如 `agy-fast-mcp --cli`）或 `review_kit.py brief`，避免裸全仓 `grep` 与全量 `git diff`。
- **板面通信与静默休眠**：
  - `post_message`、`read_board` 与 `swarm_wait` 在首次 `swarm add` 后下一轮自动挂载；仅需对方回复时 `@对方`，跨消息用 `#seq` 引用，调 `read_board` 传 `since` 批量拉增量。
  - 超 3 KB 长诊断先写会话草稿文件，看板仅贴摘要与绝对路径。
  - 工位发 `@coordinator [done]`（含分支、`git rev-parse HEAD` 原样 40 位 SHA、改动文件、末次验证退出码 `0`）后保持 `mentions_only: true` 休眠待命。
  - 启动耗时测试后直接结束回合等通知，禁用轮询；挂有 `monitor` 时在长耗时动作前留一句短状态防停滞误报。

## 2. 两道主控闸口与双防打架护栏

| 机制 | 责任方 | 硬性约束 |
| --- | --- | --- |
| 防打架护栏 1（扩权升级） | 全部编码工位 | 横向直连仅对齐接口与字段；涉跨切片改同伴文件或变更锁定契约立即 `@coordinator` 裁决，严禁私授写权 |
| 入库闸 | 主控 | 切片回报后核验 `git status --porcelain` 为空、`git -C <worktree> rev-parse HEAD` 权威 SHA、`git diff --name-status <split_base_sha>..<worker_sha>` 零越界及末次验证退出码 `0` |
| 放行/熔断闸与护栏 2 | 主控 | 编码合流期禁放审查员；多审须全员回报最新 `HEAD` 并经 `review_kit.py audit-close` 去重合并后再派返工或放行；满 2~3 轮或连续两轮同错即熔断 |

## 3. 真实合并、休眠待命与热返工

1. **`integrator` 真实合并**：从 `feat/<主题>` 拉起独立 `workspace:"share"` 的 `integrator`（主力档），传 `split_base_sha`、全部权威 `<worker_sha>`、规范与待落盘公共文档，依次真实 `git merge`（禁 `squash`/`cherry-pick`），冲突时 `@原工位` 确认。
   - 无冲突合入且原切片在当前基线全量回归通过时，`integrator` 仅跑跨模块联调与冒烟；有冲突修补后先单跑失败用例转绿再跑全量回归。
2. **快进落库与休眠保上下文**：主控核验 `integrator` 净树与权威 SHA 后，对 `feat/<主题>` 单次 `git merge --ff-only <integrator_sha>`。终审全员通过前保留全部开发工位与 `integrator` 休眠，严禁提前 `kill`。
3. **热返工路由与极小单点豁免**：
   - 仅单文件、原因明确、几行可修且无需翻大日志的极小 P1 允许主控就地修补；涉 `>=2` 文件或逻辑/测试改写一律在 swarm 内闭环。
   - 单模块 P1 唤醒原编码工位（先 `git merge --ff-only <current_head>` 再热改）；跨模块 P1 唤醒热 `integrator`；连续同错或历史分叉则 `kill` 原工位并从最新 `HEAD` 冷启新工位。

## 4. 交互式盲审、巡检退场、扫孤儿与配额切模

- **交互式 `/swarm` 盲审备选**：默认用 `engineering-run.md` 的动态 `run_workflow`；仅需板面实时互动或时间线截图时，从零新建 2~3 名只读审查员（`workspace:"inherit"`，禁 `fork`，继承主会话模型），截图回报 `Screenshot: <abs_path> | <说明>`。
- **小助手自毁与巡检退场**：工位自拉只读小助手（`workspace:"inherit"`，轻量档）在回报 `[done]` 前自行 `kill`；仅并发写盘工位 `>=4` 时挂 `monitor`，转单 `integrator` 或配额暂停即提前 `kill`。
- **终场扫孤儿**：全员对最新 `HEAD` 返回 `PASS` 并过 `audit-close` 后，主控统一 `kill` 全部工位、`integrator`、审查员与 `monitor`，再经 `swarm{action:"status"}` 清理遗留孤儿小助手。
- **配额切模与 `stopped` 复活**：遇配额耗尽严禁 `kill` 重建；待 `waiting`/`stopped` 后查 `swarm{action:"models"}` 调 `swarm{action:"model"}` 原地切模保留进度；`stopped` 成员在板面 `@<name>` 即可唤醒。
