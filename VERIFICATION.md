# VERIFICATION.md · 项目专属验收与审查剧本

供 `/agy-dev:to-spec` 与 `/agy-dev:swarm-run` 自动探测加载；聚焦 `agy-dev` 插件包、4 个内置角色包与零依赖 Python 脚本的运行态验收及高风险回归点，全仓写作规范与插件契约条款详见 `.agents/rules/agy-dev-repo.md`。

## 启动与环境准备

- 运行环境：Python 3.10+（仓库脚本与测试均为零第三方依赖标准库实现，优先使用 `python3`，执行时附带 `PYTHONDONTWRITEBYTECODE=1` 避免遗留字节码）；完整插件契约校验需本机已安装 `agy` CLI。
- 本地生效方式：无常驻守护进程；改动后如需在当前宿主体验斜杠命令与内置角色包，需手动执行 `agy plugin install .` 覆盖安装。
- 测试夹具：模块化单测（`tests/test_*.py`）均在临时目录动态构造独立插件样本、Git 仓库、虚拟日志与样本文档，无需外部账号、密钥或生产数据；对当前工作区执行只读探测脚本不修改仓内文件。

## 快速机械门禁

以下命令从仓库根目录直接执行，退出码均须为 0：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval_runner.py --dry-run --strict-lenses
agy plugin validate --strict --json .
```

如运行环境未安装 `agy` CLI，先执行 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py --skip-agy` 完成本地校验，并在交付摘要注明缺省项。

## 核心业务冒烟与交互路径

本仓库形态为 AGY 插件包与标准库 Python CLI 脚本，所有命令均可从仓库根目录直接复制执行：

| 形态 | 核心验证路径（完整相对路径命令） | 预期结果与必留证据 |
| --- | --- | --- |
| 插件、角色包与单技能校验（正向） | 运行 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py --report-budgets`、`agy plugin validate --strict --json .`、`PYTHONDONTWRITEBYTECODE=1 python3 scripts/lint_skill.py skills/swarm-run` 与 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/lint_skill.py skills/spec-grill` | 退出码均为 0、`PASSED`、`0 error(s), 0 warning(s)`，提示词正文与列表项全部过预算，且 `components.rules == 0`、`components.skills == 9`、`components.agents == 4` |
| 只读探测、Spec 中枢与审查工作台（正向） | 运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py probe --cwd .`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py check --file VERIFICATION.md`、`PYTHONDONTWRITEBYTECODE=1 python3 scripts/spec_hub.py --help`、`PYTHONDONTWRITEBYTECODE=1 python3 scripts/review_kit.py --help`、`PYTHONDONTWRITEBYTECODE=1 python3 scripts/bench_runner.py --help`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-run/scripts/resolve_spec.py --help`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-retro/scripts/digest_transcript.py --help` 与 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval_runner.py --dry-run --strict-lenses` | 退出码均为 0；探测返回 `READY`、校验返回 `PASSED` 且 `issues` 为空、各脚本帮助正常输出、离线评测 `model_calls == 0` 且 `errors`/`warnings` 均为空 |
| 门禁与异常拦截（反向拦截） | 前置条件：切至 `main` 分支运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-ship/scripts/preflight_ship.py --cwd .`；任意分支运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py probe --cwd ./__nonexistent_probe_dir__`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-run/scripts/resolve_spec.py --ref 00000000` 与 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/spec_hub.py init --cwd . --spec-root .` | 预期拦截并返回非零退出码 `2`：分别输出 `BLOCKED`/`ON_BASE_BRANCH`、`INVALID_CWD`、缺失短码错误与 `IN_REPO_FORBIDDEN`（均附 `fix`） |
| 本地安装冒烟（可选，覆盖本机插件） | 前置条件：本机具备 `agy` 环境且允许覆盖当前已装插件；执行 `agy plugin install .` | 退出码为 0 且宿主斜杠命令与内置角色包正常加载 |

## 项目专属高风险不变量

1. **双份文件字节级同步**：`scripts/lint_skill.py` 与 `skills/skill-authoring/scripts/lint_skill.py`，以及 `skills/grilling/references/question-craft.md` 与 `skills/spec-grill/references/question-craft.md` 均须保持字节完全一致，修改任一文件后须同步更新另一份。
2. **零全局规则与零钩子契约**：保持 `agy plugin validate --strict --json .` 返回 `components.rules == 0`、`components.skills == 9`、`components.agents == 4`；根目录禁止新建 `hooks.json`、`AGENTS.md`、`.agents/skills/` 或 `rules/`（其余契约条款见 `.agents/rules/agy-dev-repo.md`）。
3. **内置角色包最小权限白名单**：`agents/*.md` 严禁包含 `edit_file`/`write_file`（非 `agy-code-reviewer` 亦禁 `run_command`，`agy-retro-reader` 亦禁 `search_web`），并由 `scripts/validate_plugin.py` 与 `tests/test_validate_plugin.py` 双向锁定。
4. **跨技能契约与模块化测试同步**：修改 `skills/` 清单、双模透镜或跨技能引用时，同步更新 `README.md`、`scripts/eval_runner.py` 与模块化单测集（`tests/test_validate_plugin.py`、`tests/test_spec_hub.py`、`tests/test_resolve_spec.py`、`tests/test_digest_transcript.py`、`tests/test_preflight_ship.py`、`tests/test_verify_sop.py`）；`skills/**/*.md` 与 `agents/*.md` 严禁回流 `/compact` 命令（由 `scripts/validate_plugin.py` 强制拦截，`docs/adr/*.md` 历史背景豁免）。
5. **Spec 中枢隔离与写保护不变量**：`scripts/spec_hub.py` 须对多 Profile 账号（`.agy-profiles/<N>`）做真实家目录归一化，写命令在 `ANTIGRAVITY_CONVERSATION_ID != ANTIGRAVITY_ROOT_CONVERSATION_ID` 时机械拦截返回退出码 `2`，默认禁止落入业务 Git 仓工作树，回写底部交接区与双链 Backlink 时严禁损坏人类正文区字节，且 `digest_transcript.py --spec` 严禁跨代拉取双链关联 Spec 会话。
6. **异常分支自纠错退出码**：`scripts/spec_hub.py`、`scripts/review_kit.py`、`scripts/bench_runner.py`、`skills/create-verification/scripts/verify_sop.py`、`skills/swarm-ship/scripts/preflight_ship.py`、`skills/swarm-run/scripts/resolve_spec.py`、`skills/swarm-retro/scripts/digest_transcript.py` 与 `scripts/eval_runner.py` 遇到非法目录、缺失会话日志、短码缺失或撞码、子代理越权写 Spec、脏工作区、基线分支阻断、非法用例或校验失败时，必须返回非零退出码 `2` 并输出带 `fix` 字段的结构化 JSON。
7. **工作区实跑卫生与全仓文档扫描**：运行 Python 命令附带 `PYTHONDONTWRITEBYTECODE=1`，交付前保持 `git status --porcelain` 无未跟踪临时产物；根目录 `VERIFICATION.md` 同步受 `scripts/validate_plugin.py` 扫描，写作与脱敏规范统一遵循 `.agents/rules/agy-dev-repo.md`。

## 明确豁免项

- **按需行为评测与隔离对照 Bench 的真实模型调用**：`scripts/eval_runner.py` 仅在 `--dry-run` / `--list` 模式下零开销校验用例契约，`scripts/bench_runner.py` 为按需手动触发的隔离对照评测器，两者均不纳入默认 `unittest` 自动门禁。
- **远端发布与真实 GitHub 交互**：`git push`、创建远端 Tag、`gh pr create` 与 `agy plugin install https://...` 依赖远端权限或外网环境，跳过自动验收，仅在用户明确授权后人工抽检。
- **宿主内真实多代理会话演练**：在真实 AGY 聊天窗口里端到端触发 `/agy-dev:grilling`、动态 `run_workflow` 与 `/swarm` 并行编排及真实会话日志提取，因依赖宿主运行时交互，跳过自动阻断门禁，由发版前人工抽检确认。
- **插件图标提示**：`agy plugin validate --strict --json .` 输出的 `no logo` 仅为 `note` 级提示，无功能影响，豁免处理。
