# agy-dev 仓库开发规范

本文件位于 `.agents/rules/`，仅在打开 `agy-dev` 仓库工作区时生效，插件全局安装保持零规则注入（`components.rules == 0`）与零 `hooks.json`。

## 仓库结构

| 路径 | 职责 |
| --- | --- |
| `plugin.json` | 插件清单、双模定位与版本号 |
| `skills/` | 九个按需技能包（通用主链：`grilling`、`to-spec`、`swarm-run`、`swarm-retro`、`skill-authoring`；研发专用：`spec-grill`、`create-verification`、`debug-fix`、`swarm-ship`） |
| `agents/` | 四个内置最小权限只读角色包（`agy-scout`、`agy-code-reviewer`、`agy-doc-reviewer`、`agy-retro-reader`） |
| `docs/adr/` | 15 行内短架构决策记录 |
| `scripts/` | 持久化 Spec 中枢（`spec_hub.py`）、机械校验器（`lint_skill.py`、`validate_plugin.py`）与按需手动评测脚手架（`eval_runner.py`） |
| `tests/` | 按模块拆分的纯标准库 `unittest` 验证集（`test_validate_plugin.py`、`test_spec_hub.py`、`test_resolve_spec.py`、`test_digest_transcript.py`、`test_preflight_ship.py`、`test_verify_sop.py`） |

仓内禁止创建根级 `hooks.json`（保留主会话完全自由度）、`AGENTS.md`（触发 `agy plugin validate --strict` 告警）、`.agents/skills/` 或 `rules/`。并发业务编排使用动态 `run_workflow`（附 `with_budget`）或原生 `/swarm`，禁止落地固化业务流程的静态 `.py` 工作流脚本。

## 技能、角色包与校验约束

1. 全部 `skills/*/SKILL.md` 须通过 `scripts/lint_skill.py` 零 ERROR、零 WARN：目录名与 `name` 同为 kebab-case；单行双引号 `description` 含第三人称动作、输入产物、40~1024 字符、`用于/当` 触发词与 `勿用于/不用于` 排除边界。
2. 技能正文控制在 60~200 行（硬上限 500，超过 250 触发告警）；通用主链保持「薄通用核心 + 按需领域透镜」，伴随资源限用单层深的 `references/`、`scripts/`、`assets/`，以正斜杠相对路径加显式触发条件引用，零硬编码本机路径。
3. 全部 `agents/*.md` 须在 YAML frontmatter 中声明 `name`（与文件名一致，kebab-case）、单行双引号 `description`、`subagent: true`、`mainAgent: false` 与非空 `tools` 最小权限白名单，禁止声明 `model` 与 `color`；只读角色严禁包含 `edit_file`/`write_file`（非 `agy-code-reviewer` 亦禁 `run_command`，`agy-retro-reader` 亦禁 `search_web`）。
4. 易错解析与校验下沉至零依赖标准库脚本并输出带 `fix` 字段的自纠错提示（异常返回退出码 `2`）；`scripts/lint_skill.py` 与 `skills/skill-authoring/scripts/lint_skill.py` 保持字节级一致，`skills/grilling/references/question-craft.md` 与 `skills/spec-grill/references/question-craft.md` 保持字节级一致；高风险写删技能设置 `disable-model-invocation: true`。
5. `scripts/eval_runner.py` 仅供按需手动评测与离线 `--dry-run` 用例校验（零模型调用），不纳入默认 `unittest` 的在线模型门禁。
6. 文档写作遵循简洁表格式与现在时态，段落限 4 行内，零 emoji，中文右括号置于加粗星号外；禁用词、风格词与脱敏检查由 `scripts/validate_plugin.py` 统一校验（覆盖 `README.md`、`skills/**/*.md`、`agents/*.md` 及全仓 `.md`）。
7. 涉及 AGY 宿主工具、动态挂载机制（如 `post_message`、`read_board`、`swarm_wait` 仅在首次 `swarm add` 后挂载）或原生状态语义时，须先核查本机 `<appDataDir>/builtin/` 下的内置技能与文档，禁止仅凭当前会话工具栏或仓库内检索断言宿主能力缺失。

## 本地验证与安装

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_plugin.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
agy plugin validate --strict --json .
agy plugin install .
```

- 按需离线核验双模评测清单与透镜覆盖时可附跑 `PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval_runner.py --dry-run --strict-lenses`。
- 在本仓库完成交付合入（如 `/agy-dev:swarm-ship` 合入主分支）后，默认直接执行 `agy plugin install .` 覆盖重装本机插件，无需逐次询问确认。
- 向远端仓库执行 `git push` 前须先获用户明确确认。
