---
name: swarm-migrate
description: "Scans clean legacy devloop repositories (.loop/, AGENTS.md, .gitignore, DECISIONS.md, FEATURE_MAP.md), previews asset conversions, and applies user-confirmed migration to agy-dev. 用于把已收尾的 devloop 仓库一次性迁出到 agy-dev；勿用于半路未合并脏仓、日常功能开发或新仓冷启动。"
disable-model-invocation: true
---

# swarm-migrate · 一次性迁出 devloop 仓库

只面向工作树洁净、已收尾的 `devloop` 仓库执行一次性原地迁出，清掉旧状态机与旧入口索引，将仍生效的核心约束浓缩落入标准 AGY 目录结构。

## Workflow

1. **运行只读盘点脚本**：先执行内置只读脚本扫描当前仓库（实际调用从本技能目录拼接绝对路径），遇非零退出码立即停手并按报错提示先收尾。

```bash
python <swarm-migrate-dir>/scripts/scan_devloop.py --cwd .
```

2. **输出改动预览表**（此步零写盘）：依据脚本 JSON 输出，逐项列出拟定处置方案。

| 资产 | 默认迁移处置 | 特殊保护规则 |
| --- | --- | --- |
| `AGENTS.md` | 仅含 `devloop` 索引块时删除整文件；块外另有内容时仅剥离标记块 | 标记成对缺失或倒置时停手报错 |
| `.loop/` | 核对 `preserved_docs` 后删除整个 `.loop/` 目录 | 发现客串模式 `DESIGN.md`、`ROADMAP.md`、`CODING_STANDARDS.md` 时先移入目标目录 |
| `.gitignore` | 删除 `.loop/`、`/.loop/` 等对应忽略行 | 若 `ignores_agents` 为 true，提示用户确认是否放行 `.agents/rules/` |
| `DECISIONS.md` | 丢弃 `[superseded]` 历史行，将仍在生效的 `[active]` 约束按领域主题合并浓缩为 3~5 篇短 ADR（`docs/adr/NNN-<theme>.md`，每篇限 15 行内）后删表 | 禁止一对一拆成数十篇碎片 ADR |
| `FEATURE_MAP.md` | 无独特不变量时删除 | 若 `has_invariants` 为 true，提取不变量与验证命令至 `docs/INVARIANTS.md`（或保留精简参考并清掉失效命令） |
| 悬空命令引用 | 清理或替换为当前有效测试/校验命令 | 逐一核对脚本返回的 `dangling_refs` 清单 |
| 耐久文档 | 无损保留 `DESIGN.md`、`docs/ROADMAP.md`、`CODING_STANDARDS.md` 与已有 `docs/adr/` | 全程保持内容与路径稳定 |

3. **等待明确确认**：展示完整预览表后等待用户明确回复确认或划掉例外项，未获确认保持零写入、零删档。
4. **落地与回归核验**：按确认结果写入 `docs/adr/`（及可选 `docs/INVARIANTS.md`）、清理废弃入口与引用，运行项目原生测试或 lint 确认零退化，核对 `git status --short` 后建议提交单一 `chore: migrate from devloop to agy-dev`（严禁未经授权自动 `git push`）。

## On-Demand Scripts

- 执行迁移前必跑 `scripts/scan_devloop.py`（纯标准库只读扫描工作区洁净度、`AGENTS.md` 标记块、`.loop/` 内待保文档、`.gitignore` 冲突、`DECISIONS.md` / `FEATURE_MAP.md` 与悬空引用）。

## Gotchas

- 工作树存在未提交改动时脚本会直接返回 `DIRTY_WORKTREE` 退出码 2，必须先提交或暂存再迁出。
- 客串规范文档或 `.gitignore` 屏蔽 `.agents/` 极易被粗暴清理误伤，务必逐项对照预览表核对。
- 迁出过程只做本地改动并建议提交，远端推送须等用户额外拍板。
