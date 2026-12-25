# Description 路由触发编写模式

宿主代理仅依据 `name` 与 `description` 决定是否加载技能。应把 `description` 视为**路由契约**，而非宣传口号。

## 编写公式

`[第三人称动作动词 + 具体输入或交付物]. Use when [明确用户意图、触发场景与双语关键词]. Do not use for [最易混淆的邻近排除任务].`（中英双语团队可在后半段紧跟自然中文「用于……；勿用于……」子句。）

## 核心规则

- 采用第三人称客观动词开头（如 `Generates...`、`Audits...`、`分析……`），避免「我帮你……」「本技能可以让你……」式第一/二人称措辞。
- 写明具体输入、产物与工具信号（如 `merged PRs`、`git tags`、`SQL 漏斗查询`、`VERIFICATION.md`）。
- 列出 2~4 项最邻近的负向排除边界，阻断与相邻技能的误触发。
- 双语协作场景在末尾附用户真实会敲出的中英文关键词短语。
- 含 `: `、`#`、括号或中英混排时，用单行双引号包裹整段值。
- 控制在 120~500 字符为宜（多数加载器硬上限为 1024 字符）。

## 弱写法与强写法对照

| 技能类型 | 弱写法 | 强写法 |
| --- | --- | --- |
| **发版与变更日志** | 帮忙写发版说明。 | "Generates customer-facing release notes from merged PRs between two git tags. 用于根据两个 git tag 间已合入 PR 生成发版说明与变更日志；勿用于故障复盘或 git commit 消息。" |
| **数据查询** | 协助编写 SQL 分析语句。 | "Builds PostgreSQL funnel and retention queries against canonical product events. 用于编写产品留存、转化漏斗与周队列分析 SQL；勿用于账务对账或基础设施延迟日志。" |
| **项目脚手架** | 快速创建后端服务。 | "Scaffolds internal Go HTTP microservices matching repository layout, logging, and health-check conventions. 用于初始化新服务或新增顶层 API 域；勿用于修改既有接口或前端应用。" |
| **审查与体检** | 检查代码或变更质量。 | "Audits database migration files for lock hazards, backfill safety, and rollback gaps. 用于审查数据库迁移脚本的锁表风险、回填安全与回滚缺口；勿用于常规业务代码评审或慢查询调优。" |

## 调优闭环

- **漏触发**（该用未加载）：把漏触发真实提问里的精确动词、文件后缀、报错词与同义短语补进触发子句；严禁用 `tasks`、`data`、`helper` 等空泛词扩大范围。
- **误触发**（不该用却加载）：收窄开头核心名词短语，并把误触发的邻近任务直接写进 `Do not use for` / `勿用于` 排除子句。
