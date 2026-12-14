---
name: swarm-run
description: 在 Antigravity 原生 /swarm 中执行多切片并行编码、合流收口与内置独立审查，占据单会话工作流中 implement-spec 生态位。规划或 grilling 收敛后手动调用 /agy-dev:swarm-run 时使用。
---

# swarm-run · AGY 原生 Swarm 并行实现与内置审查

在 Antigravity 原生 `/swarm` 中编排多模块并行开发与独立验收。单会话协作节奏为：规划或 `grilling`（可选）-> `/compact`（复杂任务可先将四段共识摘要写入会话产物目录）-> `/agy-dev:swarm-run` -> `/agy-dev:swarm-retro`（发生返工或阻塞时按需，主控上下文偏大时再先 `/compact`）。

调用本技能即显式授权使用宿主 `swarm` 工具集（`title`、`models`、`add`、`model`、`kill`、`status`）。启动编队后按宿主内置 `swarm_pane` 约定维护 `plan.json` 与截图时间线：截图必须保存在对应工位自身的 `<appData>/brain/<conversation id>/` 目录，并以 `Screenshot: <absolute path> | <不超过10词说明>` 格式回传，零写入目标仓库。

## 一、客观分流与前置准备

按改动耦合度直接决定执行方式，默认直跑；仅在存量高风险改动边界存疑或用户指定模型无法精确匹配时停下确认。

| 场景 | 执行方式 |
| --- | --- |
| 单文件或强耦合单模块 | 由当前主会话直接实现、真实运行验证并收尾，说明跳过编队的原因 |
| 多模块可并行切片 | 由主控（Coordinator）激活原生 `swarm` 并按以下四步闭环推进 |

存在 Git 仓库时，从当前基线切出独立集成分支 `feat/<主题>` 并记录 `split_base_sha`；无 Git 目录（如临时视觉原型）在当前目录推进，跳过强制 `git init`。

## 二、四步编队闭环

| 步骤 | 执行主体 | 核心动作与硬核验 |
| --- | --- | --- |
| 1. 切片与并行开发 | Coders（`workspace:"share"`） | 拆 2~3 个互斥文件切片，主控将验收目标与接口契约内联进 `brief`；工位只改独占文件、真跑构建与单测、在工作区内提交，回执须附分支名、提交 SHA、改动文件、命令与退出码 |
| 2. 核验、合流与销毁 | Coordinator | 核对每个工位 `git status --porcelain` 为空且 `git diff --name-status <split_base_sha>..<worker_sha>` 零越界；按回报分支或提交 SHA 合入当前集成分支、用 `git log` 确认提交落库后，立即 `kill` 全部编码工位 |
| 3. 内置独立审查 | 单个 Reviewer（`workspace:"inherit"`） | 派单前记录 `HEAD`；从零起新会话（严禁 `fork` 主控），涉及后端、状态机、API、持久化或 Web 交互时必须在 `brief` 传入 `references/fault-checklist.md` 绝对路径并要求先读再审；审查员忽略口头汇报，仅认现场实跑、真实 diff 与进时间线截图；结束后主控必须执行 `git status --porcelain` 与 `git rev-parse HEAD` 确认零改动与工作树严格洁净 |
| 4. 返工与熔断 | Coordinator + Reviewer | 命中阻断 P1 时：局部单点由主控在最新集成分支就地修完并 `@reviewer` 复验；跨模块大改从最新 `HEAD` 新建命名修复工位（`workspace:"share"`），合流并 `kill` 后复验；满 2~3 轮或连续两轮同错即熔断交人工裁决 |

模型、端口与卫生细则：

| 维度 | 约束 |
| --- | --- |
| 模型选择 | 编码工位默认省略 `model` 沿用主控模型；指定特定模型、为审查工位选强/视觉模型或调用 `swarm{action:"model"}` 换模型前，先调 `swarm{action:"models"}` 核对精确标识 |
| 工位销毁顺序 | `kill` 会永久删除 `share` 工作区，必须先合流并核验 `git log` 落库再执行 `kill` |
| 端口与进程隔离 | 编码阶段默认只跑构建与单测；前端切片须起服时在 `brief` 分配互不重叠端口与独立浏览器会话名，同命令退出前清理子进程，严禁裸后台 `&`；审查阶段单线程运行 |
| 工作树卫生 | 运行 Python 测试时附带 `PYTHONDONTWRITEBYTECODE=1`，并在交付前清理 `__pycache__` 等未跟踪临时产物，确保 `git status --porcelain` 严格为空 |
| 审查核对清单 | 涉及后端、状态机、API、持久化或 Web 交互时，主控必传本技能 `references/fault-checklist.md` 绝对路径给 `reviewer` 先读再审；视觉与 3D 原型聚焦真跑零报错与多视角/关键帧时间线截图目视核验 |

## 三、分支收口、提交动机留档与交付

审查通过后，核查测试端口与后台进程零残留且当前工作树严格洁净，再 `kill` 审查工位并输出紧凑交付结果。存在 Git 仓库时默认停在 `feat/<主题>` 功能分支等待用户抽检（严禁未经用户明确确认直接合入 `main`）；获用户确认后再合入 `main`，在合入提交正文写入三行「选了啥 / 毙了啥 / 为啥」并删除已合并的临时功能分支。

| 场景 | 动机记录方式（3 行：选了啥 / 毙了啥 / 为啥） | 交付必含信息 |
| --- | --- | --- |
| 阶段合流或功能交付提交 | 获用户确认合入 `main` 后写入合入提交正文（显式豁免 WIP 与 typo 碎提交）；停留在功能分支待抽检时先在交付摘要中给出三行动机 | 分支与 SHA、改了啥、实跑与截图证据、选/毙/因、回滚方式 |
| PR 走 squash merge | 置顶写入 PR 描述与 squash 提交正文 | 分支与 SHA、改了啥、实跑与截图证据、选/毙/因、回滚方式 |
| 无 Git 临时原型目录 | 直接附在最终交付摘要末尾 | 改了啥、实跑与截图证据、选/毙/因 |

若本轮发生返工、命令报错或环境阻塞，在交付末尾打印当前主会话 ID 与本轮子工位 ID 列表，提示用户按需调用 `/agy-dev:swarm-retro`（主控上下文偏大时先 `/compact`）；顺风零卡点时省略该提示。
