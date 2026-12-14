# VERIFICATION.md · 项目专属验收与审查剧本

供 `/agy-dev:to-spec` 与 `/agy-dev:swarm-run` 自动探测加载；聚焦 `agy-dev` 插件包与内置脚本的运行态验收及高风险回归点，与 `.agents/rules/agy-dev-repo.md` 互补。

## 1. 启动与环境准备

- 运行环境与依赖版本：Python 3.10+（本仓库脚本与测试均为零第三方依赖标准库实现）；完整插件契约校验需本机已安装 `agy` CLI（缺省时可加 `--skip-agy` 运行本地校验）。
- 本地插件生效方式：本仓库无常驻服务进程；改动后如需在当前宿主中体验真实斜杠命令，需手动执行 `agy plugin install .` 覆盖安装，无需启停守护进程。
- 前置条件与测试夹具：单测均在临时目录动态创建独立 Git 仓库、虚拟会话日志与样本文档，无需外部账号、密钥或真实生产数据；对当前工作区执行各技能探测脚本时保持只读。

## 2. 快速机械门禁

以下命令在当前仓库已验证通过（退出码须为 0）：

```bash
python scripts/validate_plugin.py
python -m unittest discover -s tests -v
agy plugin validate --strict --json .
```

如运行环境未安装 `agy` CLI，先通过 `python scripts/validate_plugin.py --skip-agy` 完成本地静态校验，并在交付摘要中注明缺省项。

## 3. 核心业务冒烟与交互路径

本仓库形态为 AGY 插件包与零依赖 Python CLI 脚本，按以下路径做最小运行态冒烟：

| 形态 | 核心验证路径 | 必留证据 |
| --- | --- | --- |
| 插件校验与单技能检查 | 运行 `python scripts/validate_plugin.py` 与 `python scripts/lint_skill.py skills/create-verification`，确认全部技能零错误零告警且 `components.rules == 0` | 校验通过输出与 `components` 字段摘要 |
| 只读探测类脚本 | 对本仓库分别执行 `verify_sop.py probe --cwd .` 与 `scan_devloop.py --cwd .`，核对返回 `READY` 及项目形态、已有规范识别准确 | JSON 输出中的 `status` 与关键探测字段 |
| 门禁拦截类脚本 | 在 `main` 分支运行 `preflight_ship.py --cwd .`，确认正确拦截并返回 `BLOCKED`（含 `ON_BASE_BRANCH` 原因与修复建议）；执行 `extract_friction.py --help` 确认参数入口可用 | 拦截退出码、阻断码与帮助输出摘要 |
| 本地安装冒烟（可选，会覆盖本机插件） | 前置条件：具备本地 `agy` 环境且允许覆盖当前已装插件；执行 `agy plugin install .` 后确认斜杠命令列表正常加载 | 安装成功回执 |

## 4. 项目专属高风险不变量

1. **双份 linter 字节级同步**：`scripts/lint_skill.py` 与 `skills/skill-authoring/scripts/lint_skill.py` 必须保持完全一致，修改任一文件后须同步更新另一份。
2. **零全局规则注入**：插件清单与目录结构必须保持 `agy plugin validate --strict --json .` 返回 `components.rules == 0`；仓库根目录禁止新建 `AGENTS.md` 或 `.agents/skills/`，仓内协作规范仅留在 `.agents/rules/`。
3. **跨技能交接锚点一致**：新增、重命名或修改 `skills/` 内技能及其契约词时，`README.md` 技能清单、`to-spec` / `swarm-run` 对 `VERIFICATION.md` 及 `Prototype` / `选定实现路线` 的引用，以及 `tests/test_agy_dev.py` 对应断言须同步更新。
4. **全仓 Markdown 禁用词与脱敏底线**：`scripts/validate_plugin.py` 会扫描全仓所有 `.md` 文件（含根目录 `VERIFICATION.md`）；任何新增或修订文档均须避开校验器禁用词、密钥前缀、个人邮箱及本机绝对路径，且文件保持无 BOM 的 UTF-8 与 LF 换行。
5. **异常分支自纠错退出码**：`verify_sop.py`、`scan_devloop.py`、`preflight_ship.py` 遇到非法目录、脏工作区、基线分支阻断或校验失败时，必须返回非零退出码（2）并输出带 `fix` 修复提示的结构化 JSON，禁止静默返回 0。

## 5. 明确豁免项

- **远端发布与真实 GitHub 交互**：`git push`、创建远端 Tag、`gh pr create`、`agy plugin install https://...` 与 `npx skills add ...` 依赖远端权限或外网环境，跳过自动验收，仅在用户明确授权后人工抽检。
- **宿主内真实多代理会话演练**：在真实 AGY 聊天窗口里端到端触发 `/agy-dev:grilling`、`/swarm` 并行编排及真实会话日志提取，因依赖宿主运行时交互，跳过自动阻断门禁，由发版前人工抽检确认。
- **插件图标提示**：`agy plugin validate --strict --json .` 输出的 `no logo` 仅为 `note` 级提示，无功能影响，豁免处理。
