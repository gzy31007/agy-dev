# swarm-collaboration · 路线 B 原生 `/swarm` 群体协作手册

配合 `references/engineering-run.md` 路线 B（2~5 人研发并行小队）按需加载，细化板面通信纪律、两道主控闸口、真实合并与热返工、多视角审查衔接、孤儿清理与韧性切模机制。

## 1. 板面通信与动态工具纪律

- **动态挂载认知**：`post_message`、`read_board` 与 `swarm_wait` 在首次 `swarm add` 后的下一轮自动挂载；主控与各工位依托共享板面协同留痕，减少主控私有转发。
- **`@name` 仅作唤醒门铃**：只在需要对方立即回复或行动时 `@对方`，严禁把无关成员当 CC 抄送唤醒，避免空转耗尽上下文与额度。
- **跨消息用 `#seq` 引用**：引用接口约定、报错片段或前置结论时统一使用板面序号（如 `按 #14 接口签名对齐`），避免反复复贴前文或大段日志。

## 2. 两道主控闸口与双防打架护栏

| 机制 | 责任方 | 硬性约束 |
| --- | --- | --- |
| 防打架护栏 1（扩权升级） | 全部编码工位 | 横向直连仅限对齐实现细节、字段命名与调用方式；一旦涉跨切片改同伴文件，或变更已锁定契约与规范，严禁私下互授写权，立即 `@coordinator` 上报裁决 |
| 入库闸 | 主控 | 任何提交进入 `feat/<主题>` 前，主控核验 `git status --porcelain` 为空、经 `git -C <worktree> rev-parse HEAD`（或解析工位分支 ref）取权威 40 位 SHA、核对 `git diff --name-status` 零越界，再单次 `git merge --ff-only` |
| 放行/熔断闸与护栏 2（多审汇总） | 主控 | 编码与合流期严禁放审查员进场；多视角审查结果由主控去重合并为单一编号 P1/P2 清单再唤醒责任工位，严禁多名审查员向同一工位下发冲突改令；满 2~3 轮或连续两轮同错即熔断交人工裁决 |

- **共享样式与接口单一所有权**：涉前端样式或跨模块契约依赖时，在切片冻结阶段向全部并行 `brief` 强制内联共享 CSS Token、公共类名归属层（`@layer`）与接口签名表，锁定唯一写入切片，严禁不同切片重复定义同一类名。

## 3. 真实合并、休眠保上下文与热返工

1. **`integrator` 真实合并与定向验证**：在独立 `workspace:"share"` 内使用真实 `git merge` 依次合入各开发工位权威 `<worker_sha>`（严禁 `squash` 或 `cherry-pick`）；遇冲突或接口疑点直接 `@原编码工位` 确认或补交，再单写者落盘公共文档与端到端测试。局部失败修补后先单跑失败测试文件转绿，全部单点转绿后再跑最终全量回归。
2. **休眠保上下文**：`integrator` 提交经 `git merge --ff-only <integrator_sha>` 落入 `feat/<主题>` 并确认后，全部开发工位与 `integrator` 保持 `waiting` 休眠（零开销），终审通过前严禁提前 `kill`。
3. **单模块内部 P1 热返工**：唤醒休眠中的原编码工位（`brief` 内联定向测试前置约束），令其先 `git merge --ff-only <current_head>` 同步最新集成分支再原地热改、单跑失败用例转绿后全量回归、提交并回报 `@coordinator [done]`。
4. **跨模块联调或 E2E P1 热返工**：直接唤醒休眠中的热 `integrator`（`brief` 内联定向测试前置约束），原地修复并按先单点后全量流程提交回报。
5. **冷启动换人兜底**：原工位连续同错、思路偏题或历史分叉导致 `git merge --ff-only` 失败时，立即 `kill` 原工位并从最新 `HEAD` 起新命名 `workspace:"share"` 修复工位（默认 `Helium High`）冷启动闭环。

## 4. 多视角盲审衔接（内置角色与 `/swarm`）

- **默认首选**：合流入库锁定 `HEAD` 后，按 `references/engineering-run.md` 第 4 节范式通过动态 `run_workflow`（带 `with_budget`）并发调用 2~3 个内置只读角色 `agy-code-reviewer` 并汇总为单一 P1/P2 清单。
- **交互式 `/swarm` 审查备选**：仅需在共享板面实时交互、或需保留时间线目视截图时，从零新建 2~3 名只读审查员（`workspace:"inherit"`，严禁 `fork` 主控，省略 `model` 继承主会话模型），触发门槛为改动横跨前后端、含 Web/3D 界面或涉高风险安全面（普通多模块保持 1 名）。
- **分片维度**：
  - **正确性与契约视角**：核验 diff、验收命令、`VERIFICATION.md` 冒烟路径与边界测试；
  - **安全与状态边界视角**：加载 `references/fault-checklist.md` 核查鉴权、输入校验、并发状态与异常回滚；
  - **界面动态核验视角**（含 Web/3D 时）：启动真实页面验证交互路径与零报错，按 `swarm_pane` 约定回传 `Screenshot: <absolute path> | <不超过10词说明>`。

## 5. 工位自拉只读小助手与终场孤儿清理

- **按需拉起与自毁**：编码工位或 `integrator` 跨文件检索参考实现或核对调用方时，可自拉 1 名只读小助手（`workspace:"inherit"`，默认 `Helium Medium`，严禁改盘）。拉起它的父工位须在发送 `@coordinator [done]` 前自行 `kill` 该小助手。
- **终场扫孤儿**：宿主 `kill` 父工位不会级联销毁其自拉小助手。终审通过清场时，主控先统一 `kill` 全部开发工位、`integrator`、审查员与未退场 `monitor`，再调用 `swarm{action:"status"}` 逐一核查并销毁残留孤儿小助手。

## 6. 原生 `swarm_monitor` 巡检与长测试报备

- **触发门槛**：仅并发写盘工位 >= 3 名时，主控按需加挂 1 名 `monitor`（`workspace:"inherit"`，默认 `Helium Medium`），并在 `brief` 指明其担任巡检员且要求加载内置 `swarm_monitor` 技能。
- **长测试防误判报备**：内置 `swarm_monitor` 每 3 分钟巡检全队停滞状态。存在 `monitor` 时，任何工位启动预计耗时超 2 分钟的后台异步测试或构建前，须先在板面发一句简短状态说明，随后结束回合静默等系统完成通知（禁用 `manage_task` 轮询与 `swarm_wait`）。
- **提前退场**：全部并行切片通过入库闸转入单 `integrator` 合流，或编队进入配额暂停期时，主控立即提前 `kill` 只读无状态 `monitor`，杜绝单线阶段空转与滞后误报。

## 7. 配额耗尽原地切模与 `stopped` 复活

- **严禁 `kill` 重建**：任意成员遇配额耗尽、限流或低配额失败时，原地切模以保留工作树与上下文进度。
- **切模步骤**：先调 `swarm{action:"models"}` 核对精确标识与剩余额度；待目标成员进入 `waiting`（或 `stopped`）后，调用 `swarm{action:"model", name:"<worker>", model:"<target_model>"}` 保留会话原地切换并简述原因，目标优先选用主会话当前可用模型或用户指定模型。
- **`stopped` 成员复活**：宿主或会话重启导致成员在 `swarm{action:"status"}` 中呈 `stopped` 时，直接在板面 `@<name>` 即可原地唤醒续跑。
