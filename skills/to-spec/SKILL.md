---
name: to-spec
description: "Synthesizes settled session plans (/agy-dev:grilling, /plan, ui-audit, roadmap slices, or /agy-dev:debug-fix bug diagnoses) and auto-detected repository standards into a single spec file in AGY session artifacts. 用于规划或需求收敛后、运行 /compact 或交付 /agy-dev:swarm-run 之前固化执行契约；勿用于需求追问、编码实现或直接修改仓库源码。"
---

# to-spec · 规划转单份执行契约

将当前会话内已达成的规划结论与仓库适用规范浓缩为单一执行契约，作为 `/compact` 与 `/agy-dev:swarm-run` 之间的零追问交接文档。

## Workflow

1. **零追问收敛输入**：从当前会话直接提取目标、改动范围、用户确认的豁免或排除项、验收命令与受影响文件，保持仓库源码零写入；确有阻断级缺口仅在产物末尾单列 `待确认项`。
2. **自动探测并锁定仓库规范**：按顺序只读核查当前仓库文件（缺省静默跳过），仅摘录与本次改动区域相关的有效条款及文件路径。

| 探测文件 | 锁定规则 |
| --- | --- |
| `VERIFICATION.md` | 锁定项目专属启动命令、核心冒烟路径、高风险不变量与豁免项 |
| `DESIGN.md` | 前端或 UI 改动必读，锁定色彩 Token、布局交互底线与用户确认保留的 `ui-audit` 硬伤 |
| `CODING_STANDARDS.md` | 锁定适用编码约定与质量门槛 |
| `GLOSSARY.md` | 锁定领域术语标准定义与禁用别名，保持契约全文用词一致 |
| `docs/adr/*.md` | 仅读取与受影响模块相关的有效 ADR 决策 |
| 目标目录 `AGENTS.md` 与 `.agents/rules/*.md` | 锁定局部目录约束、测试入口与构建校验命令 |
| 项目清单与测试配置（`package.json`、`pyproject.toml`、`Cargo.toml`、`go.mod` 等） | 锁定项目实际测试运行器、脚本入口与框架名称，第 5 节实跑命令以配置真源为准，严禁凭习惯写死 `Vitest`/`Jest` 等框架名 |

3. **核验文件路径与受影响测试**：定稿第 4 节「预期改动文件」前执行只读盘面核查，严格遵循「先通过 `glob` 或搜索枚举确认路径存在，再批量读取源码文件」顺序，严禁凭记忆猜路径直接读取；真正新增文件显式标注为 `[新建]`。若本次改动调整既有符号、对外接口或行为契约，只读搜索测试与夹具目录排查受影响断言文件，一并补齐进第 4 节。
4. **写入会话产物目录**：将契约写入 `<appData>/brain/<conversation-id>/spec.md`（若同会话已有其他主题产物，则改写 `<slug>-spec.md` 防覆盖）。正文中将已锁定条款与豁免项显式分离：锁定条款具备阻断效力，未锁定纯主观润色归非阻塞建议。上游 `/agy-dev:grilling` 产出的已定决策、选定实现路线、拟复用现成方案、已确认 Prototype 路径与保留要素（仅作设计参考蓝本，正式开发须按项目规范重写）写入第 1 节，锁定术语写入第 3 节，验收缝隙写入第 5 节，已确认待落盘的 `docs/adr/NNN-<slug>.md` 与 `GLOSSARY.md` 变更列入第 4 节「预期改动文件」，防 `/compact` 丢失。若任务涉及多模块并行编码，按需在第 1 节补充跨模块接口契约摘要（涉及前端并行切片时一并补充共享样式 Token 与公共类名单一所有权摘要），并在第 5 节注明多视角并行审查维度（如前后端、Web/3D 界面或高风险安全面），简单单模块任务缺省跳过。

```markdown
## 1. 目标与范围
## 2. 用户豁免项
## 3. 已锁定仓库规范
## 4. 预期改动文件
## 5. 验收标准与实跑命令
## 6. 待确认项与风险
```

5. **输出交接路径**：写入后在回复末尾单行打印 `Spec: <absolute-path>`，提示用户若随后执行 `/compact`，请在摘要中保留该绝对路径供 `/agy-dev:swarm-run` 直接读取。
6. **可选 GitHub Issue 留档**（默认跳过）：仅当用户明确要求跨设备或多天追踪时，依次核验 `gh auth status`、`git remote get-url origin` 与 `gh repo view --json nameWithOwner,visibility`；面对公开仓库先展示剔除本机路径、内部地址与密钥的预览并获用户明确确认后再建 Issue。

## Gotchas

- 短小清晰且无需 `/compact` 的任务可直接调用 `/agy-dev:swarm-run`，无需多走一次本技能。
- 严禁凭记忆猜路径直接读取或写入第 4 节；先通过 `glob` 或搜索枚举确认路径存在，再批量读取源码文件，新增文件显式标注 `[新建]`。
- 严禁把临时 `spec.md` 写入仓库工作树，保持代码库工作区洁净。
- 面对 `ui-audit` 清单时，仅将用户确认保留的必改硬伤列入锁定阻断条款，保留被划掉豁免项供审查跳过。
