# swarm-run · 研发执行与独立代码盲审透镜

适用于代码、架构、配置、构建与测试改动任务，覆盖规范快扫、动态摸底、路线 A/B 执行、三合一确定性审查工作台（`scripts/review_kit.py`）与全员放行闸。

## 1. 契约快扫、广度摸底与分支基线

1. **契约与规范锁定**：带 `Spec: <ref>` 经 `scripts/resolve_spec.py` 读主 Spec 与附页，核对未清批注、`unresolved_todos`、`draft_details` 与 `review_stale`；无 Spec 时快扫 `VERIFICATION.md`、`docs/adr/` 与 `.agents/rules/`。
2. **路线与要素透传**：锁定条款作阻断项，未锁定主观偏好归非阻塞建议；上游选定方案与原型保留要素内联进编码与审查 `brief`，编码按工程规范重写。
3. **广度只读摸底**：陌生目录或跨模块摸底时，由主控枚举关键文件路径并划清互斥边界，现场拼短 `run_workflow`（带 `with_budget`）并行派 `agy-scout`（无列目录与命令行工具，短规范文档并入主会话直读）：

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

4. **Git 分支基线**：新建 `feat/<主题>` 前核对当前是否位于默认主干；若停在未合入旧特性分支先请用户确认切回主干或叠枝，切枝后记录 `split_base_sha`；无 Git 目录原地推进。
5. **跨会话断点续跑**：逼近配额时在 `<appData>/brain/<conversation-id>/scratch/checkpoint.md` 写断点（第 1 行累加 `agy-source-sessions`），末尾输出 `Spec: <8位短码>/checkpoint`，终审通过后经 `--extra-sessions` 签回。

## 2. 路线 A（单模块）与路线 B（多模块 `/swarm`）

- **路线 A**（单文件或强耦合单模块）：主会话直改，遵循「定向先于全量」——先跑失败定向用例转绿，确认无待改再跑全量回归；提交锁 `HEAD`（无 Git 用 `review_kit.py brief` 锁指纹）后派审。纯拼写微调豁免。
- **路线 B**（2~5 人并行切片）：先读 `references/swarm-collaboration.md`。冻结 2~3 个互斥切片并内联共享接口与路径禁令；各切片提交后主控核验权威 SHA 与零越界，由 `integrator` 真实 `git merge` 合流并快进落入 `feat/<主题>`，终审前保持工位休眠。

## 3. 三合一确定性审查工作台与多视角盲审

编码与合流期严禁放审查员进场；合流锁 `HEAD` 后开展独立盲审（只读禁改盘、严禁 `fork` 主控，默认省略 `model` 继承主会话模型）。

- **统一工具入口**（`scripts/review_kit.py`）：
  - `brief`：传 `--base`/`--head`（二审传 `--prev-reviewed`）与 `--paths`，一次输出变动行数、总行数、整读标记、紧凑差异与净树态；大改或删除文件经 `--show-old` 查基线内容；无 Git 仓输出 SHA-256 指纹。
  - `check`：将项目确认的多条短快检收拢为单次执行，核对跑前跑后工作树快照（意外写入即停放行并保留现场）、每条超时、真实退出码与尾部汇总（支持正/反向断言与静默声明），超长日志落仓外临时目录。
  - `audit-close`：派审锁应收回报清单（含视觉审查及必检类别），收齐后核对完整性；拦截缺报、截断、审错版本、遗留被吞、无复测证据、仅改脚本绕过及延期漏摘要，全员最新基线零发现免填表。
- **多视角并发盲审**：普通改动派 1 名 `agy-code-reviewer`；横跨前后端、含界面或高风险安全面时，用动态 `run_workflow`（`with_budget`，限 3 名、1 小时、禁 `max_tokens`）并发 2~3 个排他视角（后端/界面附 `references/fault-checklist.md`），主控去重合并再返工：

```python
angles = [
    "契约与测试视角：排他负责指定测试与契约文件；经 review_kit.py brief/check 核验改动、验收命令与断言强度。",
    "安全与状态边界视角：排他负责指定核心源码；先读 references/fault-checklist.md 核查入参、鉴权、并发与回滚。",
]

async def review(scope):
    return await parallel(angles, lambda a: agent(
        f"{a}\n目标基线：{head_sha}；只读禁止写盘，返回带文件行号的 P1/P2 与裁决。",
        schema={"type": "string"},
        role=a.split("：", 1)[0],
        type_name="agy-code-reviewer",
    ))

reports = await with_budget(review, max_agents=3, max_seconds=3600)
for item in reports: log(item)
```

- **全员 PASS、热修收敛与审后增量复审**：
  - 须等待全部已派审查员均对同一最新 `HEAD` 返回 `PASS` 并通过 `audit-close` 方可放行；截断落盘的输出须用 `read_file` 读完全文核对终裁。
  - 局部打回时热修轮仅闭环 P1 并横查同源兄弟路径，冻结已 `PASS` 视角的非阻塞高危 P2；连续返工满 2~3 轮即熔断。
  - 终审 `PASS` 后除 1~2 处纯拼写微调外，凡触及 `>=3` 文件、核心接口/安全边界，或修改行为规则、技能/角色指令、校验与测试逻辑，须重新锁 `HEAD` 补跑增量盲审（`--prev-reviewed <prev_sha>`）。
  - 审后核验 `git status --porcelain` 为空、`HEAD` 未变，并及时回收本轮盲审子代理。

## 4. 模型、资源卫生与交付交接

| 维度 | 强制约束 |
| --- | --- |
| 模型与巡检 | `/swarm` 派发前先 `swarm{action:"models"}` 核对标识；摸底与只读小助手选轻量档，编码与合流选主力档，审查省略 `model` 继承主会话；仅并发写盘工位 `>=4` 时按需挂 `swarm_monitor`，转单 `integrator` 即提前 `kill` |
| 进程与临时文件 | 并发起服分配不重叠端口并同命令清子进程；临时只读探针仅落 `/tmp` 并自清，Python 必带 `PYTHONDONTWRITEBYTECODE=1` |
| 回签与发版交接 | 停在 `feat/<主题>`；带 Spec 时主会话调 `scripts/resolve_spec.py --ref <id> --record --stage run --branch <分支> --reviewed-sha <8位SHA> [--deferred "<延期摘要>"] --note "<证据>"` 回签，末尾单行输出 `Reviewed: <8位SHA>` 与 `Spec: <8位id>`；发版一律交 `/agy-dev:swarm-ship` |
| 复盘衔接 | 遇返工、报错或阻塞时，带 Spec 提示 `/agy-dev:swarm-retro Spec: <8位id>`，无 Spec 输出 `Retro: <8位短码>`；零卡点省略 |
