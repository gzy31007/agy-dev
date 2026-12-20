# agy-dev 仓库开发规范

本文件位于 `.agents/rules/`，仅在打开 `agy-dev` 仓库工作区时生效，插件全局安装保持零规则注入（`components.rules == 0`）。

## 仓库结构

| 路径 | 职责 |
| --- | --- |
| `plugin.json` | 插件清单与版本号 |
| `skills/` | 九个按需技能包（`grilling`、`to-spec`、`create-verification`、`debug-fix`、`swarm-run`、`swarm-ship`、`swarm-retro`、`skill-authoring`、`swarm-migrate`） |
| `docs/adr/` | 15 行内短架构决策记录 |
| `scripts/` | `lint_skill.py` 与 `validate_plugin.py` 校验器 |
| `tests/` | 纯标准库 `unittest` 验证集 |

仓内禁止创建根级 `AGENTS.md`（触发 `agy plugin validate --strict` 告警）或 `.agents/skills/`（避免安装工具重复装入开发期技能）。

## 技能编写与校验约束

1. 全部 `skills/*/SKILL.md` 须通过 `scripts/lint_skill.py` 零 ERROR、零 WARN：目录名与 `name` 同为 kebab-case；单行双引号 `description` 含第三人称动作、输入产物、40~1024 字符、`用于/当` 触发词与 `勿用于/不用于` 排除边界。
2. 正文控制在 60~200 行（硬上限 500，超过 250 触发告警）；伴随资源限用单层深的 `references/`、`scripts/`、`assets/`，以正斜杠相对路径加显式触发条件引用，零硬编码本机路径。
3. 易错解析与校验下沉至零依赖标准库脚本并输出自纠错提示；高风险写删技能设置 `disable-model-invocation: true`。
4. 文档写作遵循简洁表格式与现在时态，段落限 4 行内，零 emoji；禁用词、风格词与脱敏检查由 `scripts/validate_plugin.py` 统一校验。
5. 涉及 AGY 宿主工具、动态挂载机制（如 `post_message`、`read_board`、`swarm_wait` 仅在首次 `swarm add` 后挂载）或原生状态语义时，须先核查本机 `<appDataDir>/builtin/` 下的内置技能与文档，禁止仅凭当前会话工具栏或仓库内检索断言宿主能力缺失。

## 本地验证与安装

```bash
python scripts/validate_plugin.py
python -m unittest discover -s tests -v
agy plugin install .
```

- 在本仓库完成交付合入（如 `/agy-dev:swarm-ship` 合入主分支）后，默认直接执行 `agy plugin install .` 覆盖重装本机插件，无需逐次询问确认。
- 向远端仓库执行 `git push` 前须先获用户明确确认。
