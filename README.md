# agy-dev

Antigravity（AGY）原生双模协作插件，面向软件研发与日常学习办公两类场景。插件采用「薄通用核心 + 按需领域透镜」与混合双引擎（动态 `run_workflow` + 原生 `/swarm`），内置 9 个按需技能与 4 个最小权限专职角色包，保持零全局规则注入（`components.rules == 0`）与零 `hooks.json`。

## 安装与更新

作为 AGY 原生插件安装（重复执行同一命令即可覆盖更新）：

```bash
agy plugin install https://github.com/gzy31007/agy-dev
```

## 双模架构与引擎分工

主链技能按任务本质自动挂载领域透镜，避免以 `.git` 目录存在与否机械切分场景：

| 模式 | 适用场景 | 典型编排方式 |
| --- | --- | --- |
| 软件研发模式 | 功能开发、重构、缺陷排查、项目验收与分支发版 | 动态 `run_workflow` 并发摸底与多视角代码盲审；多模块并行改代码走原生 `/swarm`（工作树隔离 + 单写者合流） |
| 学习办公模式 | 行业调研、报告撰写、多源资料综述、方案审校与会话复盘 | 动态 `run_workflow` 并行消化多源资料，草稿入会话临时目录，成品直落目标路径，经独立文档盲审后热修定稿 |

## 技能清单（9 个）

通用主链（5 个技能）同时服务软件研发与学习办公；研发专用（4 个技能）仅在代码仓场景按需触发：

| 技能 | 分组 | 职责 |
| --- | --- | --- |
| `/agy-dev:grilling` | 通用主链 | 沿设计树分轮追问需求、可行性与边界，按需挂载工程透镜并调度只读侦察摸底 |
| `/agy-dev:to-spec` | 通用主链 | 零追问浓缩当前会话共识为单份契约，研发契约落集中 Spec 目录、学习办公保持落 `brain/` 隔离 |
| `/agy-dev:swarm-run` | 通用主链 | 双模执行与独立盲审引擎：读取主 Spec 与细化附页按路线 A/B 执行，终审通过后回签分支与已审 SHA |
| `/agy-dev:swarm-retro` | 通用主链 | 脱水会话日志并用动态 `run_workflow` 并行提炼摩擦，支持传 `Spec: <ref>` 一键拉齐该 Spec 全链非 `retro` 会话 |
| `/agy-dev:skill-authoring` | 通用主链 | 按最小增量与渐进披露原则设计、审计、精简与校验 Agent 技能包 |
| `/agy-dev:spec-grill` | 研发专用 | 在 Markdown 阅读器共编持久化活 Spec，支持增量批注修订、细化附页单开会话打磨与平等 Spec 双向链接 |
| `/agy-dev:create-verification` | 研发专用 | 探测目标仓库并实跑验真，创建或增量刷新项目专属 `VERIFICATION.md` 验收剧本 |
| `/agy-dev:debug-fix` | 研发专用 | 依据真实报错复现故障、隔离根因，先报诊单获批后最小修复，可选读取并回签既有 Spec |
| `/agy-dev:swarm-ship` | 研发专用 | 执行机械预检（支持 `--spec` 自动提取最新已审 SHA 与批注告警），授权交付后回写最终状态 |

## 持久化 Spec 中枢与确定性工具底座（研发 Dev Loop）

研发主链共用零依赖标准库底座：

- **Spec 中枢**（`scripts/spec_hub.py`）：默认将 Spec 持久化到真实家目录 `~/.agy-specs/<project>/<YYYY-MM-DD>-<slug>/spec.md`（支持 `AGY_SPEC_ROOT` 与历史 `brain/` 回退），跨账号共享且隔离于业务 Git 仓。研发契约初始为草稿，经共用 `preflight` 与 `check-snippet` 预检通过后定稿锁内容指纹，防跳过定稿与改版后沿用过期审查。
- **三合一审查工作台**（`scripts/review_kit.py`）：提供 `brief`（变更快照与字节/行数双控、无 Git SHA-256 指纹）、`check`（批量快检保尾运行器与跑前跑后工作树快照核对）与 `audit-close`（发现与视觉结案完整性核验）。
- **硬体积预算与复盘保真**：`scripts/validate_plugin.py` 机械约束角色与技能正文及单条列表项长度并报告「技能 + 透镜」组合加载总量；`digest_transcript.py` 支持按步号从完整日志懒补全截断裁决、常规附页行差异与长命令折叠脱敏。

无 Spec 的轻量小修与学习办公简报照常零强制接入。

## 内置专职角色包（4 个）

`agents/` 目录提供 4 个 AGY 插件内置子代理，均配置显式最小权限工具白名单，严禁改写仓内文件：

| 角色包 | 职责 | 工具白名单 |
| --- | --- | --- |
| `agy-scout` | 并行检索仓内文件或联网查证公开资料，返回带出处锚点的精炼事实 | `read_file`, `search_web` |
| `agy-code-reviewer` | 只读代码并按需运行测试或构建命令验真，输出分级代码盲审裁决 | `read_file`, `run_command`, `manage_task` |
| `agy-doc-reviewer` | 只读审校文档成稿并按需联网核查事实，输出分级修改意见 | `read_file`, `search_web` |
| `agy-retro-reader` | 纯只读分析脱水会话摘要，提炼显性硬卡点与隐性软摩擦 | `read_file` |

## 可选配套

需单界面前端视觉与交互审计时，可额外安装独立的 `loop-ui-audit` 技能。

## 本地校验与自迭代

克隆本仓并打开工作区即可复用 `.agents/rules/agy-dev-repo.md` 仓库规范，改动后执行以下命令校验并覆盖安装本地插件：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
agy plugin validate --strict --json .
agy plugin install .
```

如需离线检查双模路由行为评测用例（零模型调用，按需手动执行），可运行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval_runner.py --dry-run
```

如需运行严格隔离的真实 AGY 基线对照评测（手动按需触发，零污染本机配置与 `~/.agy-specs`），可运行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/bench_runner.py --help
```
