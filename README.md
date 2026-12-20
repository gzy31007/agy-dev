# agy-dev

Antigravity（AGY）原生单会话研发工作流插件，提供 9 个按需技能串联深度追问、规划固化、项目验收剧本生成、故障复现修复、并行编码审查、合入发版、环境复盘、技能编写与老仓迁移。

## 安装与更新

作为 AGY 原生插件安装（重复执行同一命令覆盖更新）：

```bash
agy plugin install https://github.com/gzy31007/agy-dev
```

若宿主仅加载纯技能目录，可使用跨平台命令安装本插件内技能：

```bash
npx skills add gzy31007/agy-dev -g
```

## 技能清单

| 技能 | 职责 |
| --- | --- |
| `/agy-dev:grilling` | 沿设计树深挖需求、评估可行性与优劣、探索实现路线与现成轮子并支持创意 Prototype，非代码任务保持轻量 |
| `/agy-dev:to-spec` | 零追问浓缩当前会话已定规划与仓库锁定规范，默认写入 AGY 会话产物目录 |
| `/agy-dev:create-verification` | 探测目标项目并实跑验真，创建或增量刷新项目专属 `VERIFICATION.md` 验收与审查剧本 |
| `/agy-dev:debug-fix` | 依据真实报错线索复现故障、隔离根因、先报诊单获批后做最小修复或分流复杂问题 |
| `/agy-dev:swarm-run` | 消费 spec 或会话规划执行纯 `build + review`（单模块子代理复审 / 多模块原生 `/swarm` 点对点协作与热返工） |
| `/agy-dev:swarm-ship` | 执行机械预检、输出三块抽检摘要并按授权完成合主干、PR 交接或语义化版本发版 |
| `/agy-dev:swarm-retro` | 基于本地会话日志与 Git 历史提取真实摩擦信号并提出环境改进提案 |
| `/agy-dev:skill-authoring` | 按最小增量与渐进披露原则设计、审计、精简与校验 Agent 技能包 |
| `/agy-dev:swarm-migrate` | 面向干净工作区扫描并经确认后将原 `devloop` 仓库一次性迁出至 `agy-dev` |

## 可选配套

需单界面 UI 审计时，可外挂安装 `gzy31007/devloop-skills` 中的 `loop-ui-audit` 技能。若通过 `npx skills add gzy31007/agy-dev -g` 安装，本仓 `grilling` 与 `devloop-skills` 同名技能互斥，同一宿主仅保留一份即可。

## 跨设备本地校验与自迭代

克隆本仓并在工作区打开后即可复用 `.agents/rules/agy-dev-repo.md` 规范，每次改动后执行以下命令验证并重装本地插件：

```bash
python scripts/validate_plugin.py
python -m unittest discover -s tests -v
agy plugin install .
```
