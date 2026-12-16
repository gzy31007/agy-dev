# VERIFICATION.md · 项目专属验收与审查剧本

供 `/agy-dev:to-spec` 与 `/agy-dev:swarm-run` 自动探测加载；聚焦 `agy-dev` 插件包与零依赖 Python 脚本的运行态验收及高风险回归点，全仓写作规范与插件契约条款详见 `.agents/rules/agy-dev-repo.md`。

## 启动与环境准备

- 运行环境：Python 3.10+（仓库脚本与测试均为零第三方依赖标准库实现，优先使用 `python3`，执行时附带 `PYTHONDONTWRITEBYTECODE=1` 避免遗留字节码）；完整插件契约校验需本机已安装 `agy` CLI。
- 本地生效方式：无常驻守护进程；改动后如需在当前宿主体验斜杠命令，需手动执行 `agy plugin install .` 覆盖安装。
- 测试夹具：单测均在临时目录动态构造独立 Git 仓库、虚拟日志与样本文档，无需外部账号、密钥或生产数据；对当前工作区执行只读探测脚本不修改仓内文件。

## 快速机械门禁

以下命令从仓库根目录直接执行，退出码均须为 0：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
agy plugin validate --strict --json .
```

如运行环境未安装 `agy` CLI，先执行 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py --skip-agy` 完成本地校验，并在交付摘要注明缺省项。

## 核心业务冒烟与交互路径

本仓库形态为 AGY 插件包与标准库 Python CLI 脚本，所有命令均可从仓库根目录直接复制执行：

| 形态 | 核心验证路径（完整相对路径命令） | 预期结果与必留证据 |
| --- | --- | --- |
| 插件与单技能校验（正向） | 运行 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py` 与 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/lint_skill.py skills/create-verification` | 退出码为 0、`PASSED`、`0 error(s), 0 warning(s)` 且 `components.rules == 0` |
| 只读探测与校验脚本（正向） | 运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py probe --cwd .`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py check --file VERIFICATION.md`、`PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-retro/scripts/digest_transcript.py --help`，以及干净工作树下的 `PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-migrate/scripts/scan_devloop.py --cwd .` | 退出码均为 0；探测返回 `READY`、校验返回 `PASSED` 且 `issues` 为空、帮助信息正常输出 |
| 门禁与异常拦截（反向拦截） | 前置条件：切至 `main` 分支运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/swarm-ship/scripts/preflight_ship.py --cwd .`；任意分支运行 `PYTHONDONTWRITEBYTECODE=1 python3 skills/create-verification/scripts/verify_sop.py probe --cwd ./__nonexistent_probe_dir__` | 预期拦截并返回非零退出码 `2`：前者输出 `BLOCKED` 与 `ON_BASE_BRANCH`（附 `fix`），后者输出 `INVALID_CWD`（附 `fix`） |
| 本地安装冒烟（可选，覆盖本机插件） | 前置条件：本机具备 `agy` 环境且允许覆盖当前已装插件；执行 `agy plugin install .` | 退出码为 0 且宿主斜杠命令列表正常加载 |

## 项目专属高风险不变量

1. **双份 linter 字节级同步**：`scripts/lint_skill.py` 与 `skills/skill-authoring/scripts/lint_skill.py` 必须保持字节完全一致，修改任一文件后须同步更新另一份。
2. **零全局规则注入**：保持 `agy plugin validate --strict --json .` 返回 `components.rules == 0` 与 `components.skills == 9`；根目录禁止新建 `AGENTS.md` 或 `.agents/skills/`（其余契约条款见 `.agents/rules/agy-dev-repo.md`）。
3. **跨技能交接锚点一致**：修改 `skills/` 技能清单或跨技能契约词时，`README.md`、`skills/to-spec/SKILL.md`、`skills/swarm-run/SKILL.md` 与 `tests/test_agy_dev.py` 对应断言须同步一致。
4. **异常分支自纠错退出码**：`skills/create-verification/scripts/verify_sop.py`、`skills/swarm-migrate/scripts/scan_devloop.py`、`skills/swarm-ship/scripts/preflight_ship.py`、`skills/swarm-retro/scripts/digest_transcript.py` 遇到非法目录、缺失会话日志、脏工作区、基线分支阻断或校验失败时，必须返回非零退出码 `2` 并输出带 `fix` 字段的结构化 JSON。
5. **工作区实跑卫生与全仓文档扫描**：运行 Python 命令附带 `PYTHONDONTWRITEBYTECODE=1`，交付前保持 `git status --porcelain` 无未跟踪临时产物；根目录 `VERIFICATION.md` 同步受 `scripts/validate_plugin.py` 扫描，写作与脱敏规范统一遵循 `.agents/rules/agy-dev-repo.md`。

## 明确豁免项

- **远端发布与真实 GitHub 交互**：`git push`、创建远端 Tag、`gh pr create`、`agy plugin install https://...` 与 `npx skills add ...` 依赖远端权限或外网环境，跳过自动验收，仅在用户明确授权后人工抽检。
- **宿主内真实多代理会话演练**：在真实 AGY 聊天窗口里端到端触发 `/agy-dev:grilling`、`/swarm` 并行编排及真实会话日志提取，因依赖宿主运行时交互，跳过自动阻断门禁，由发版前人工抽检确认。
- **插件图标提示**：`agy plugin validate --strict --json .` 输出的 `no logo` 仅为 `note` 级提示，无功能影响，豁免处理。
