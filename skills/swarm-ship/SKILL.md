---
name: swarm-ship
description: "Runs deterministic preflight checks, presents a compact review brief, and executes safe branch merges, PR handoffs, or semantic-version releases after verification passes. 用于验证通过后将特性分支合入主干、提交 PR 或执行语义化版本发版（支持携带 Spec: <ref> 自动接棒并回写交付状态）；勿用于需求追问、编码实现、未验证的脏树合入或复盘分析。"
disable-model-invocation: true
---

# swarm-ship · AGY 原生合入与发版交付

承接 `/agy-dev:swarm-run` 或本地独立验证完成后的交付收口，保持无状态与零本地凭据写入。支持新开干净会话携带 `Spec: <ref>` 自动提取最新已审 SHA、变更目标与实跑证据，并在交付完成后将最终 SHA/Tag 签回 Spec 底部交接区。

## Workflow

1. **运行机械预检**：先执行零依赖预检脚本核查工作树、分支基线、主干分叉、敏感信息、审后未审提交、标签冲突及 Spec 告警。若入口携带 `Spec: <ref>`，直接传 `--spec <ref>` 自动读取 Spec 最新 `reviewed_sha`（显式 `--reviewed-sha` 优先）并扫描未消费 `> [!QUESTION]` 批注、未填 `TODO:` 与未定稿 `draft_details`（严禁对细化附页直接发版）。返回 `BLOCKED`（退出码 `2`）时按 `blockers[].fix` 原样汇报并停手，严禁跳过预检。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 <swarm-ship-dir>/scripts/preflight_ship.py --cwd . --mode <merge|release|pr> [--spec <Spec短码或路径>] [--base <主干>] [--tag vX.Y.Z] [--reviewed-sha <已审SHA>]
```

2. **输出三块抽检摘要与授权判定**：在改动主干或远端前，零写盘展示以下三块内容（跨会话发版仅依据 Spec 正文与交接区及 Git 预检状态，严禁翻读原始 `transcript.jsonl` 日志）：

| 摘要块 | 必填内容 |
| --- | --- |
| `改动概览` | 目标模式、当前分支、目标主干、`HEAD` SHA、待交付文件清单（超截断上限标明总数）；若 `local_base_ahead > 0`、`stacked_branches`、`unreviewed_commits_after_review`、`unresolved_questions`、`unresolved_todos` 或 `draft_details` 非空，须逐项显式标出 |
| `实跑证据` | 本次交付前通过的校验、构建与测试结果（带 Spec 时同步采信其底部实跑记录与验收判据） |
| `风险与回滚` | 可逆性评估（本地合入可逆、远端标签与 Release 难逆）、审后未审改动或遗留批注风险提示与一条可执行回滚命令 |

   - **默认一次拍板**：在回复正文直接列出带编号的具体可选项（合入方式、是否推送远端；若分支混杂多个不相关主题，额外提供「按主题拆分为多条提交」选项），严禁仅留冒号或依赖外部弹窗组件；未获明确授权时默认仅本地落地。
   - **免冗余二次确认豁免**：仅在 `merge` 或 `pr` 模式下，当用户首轮指令已同时明确指定「合入策略（如 squash / ff-only）、目标分支与是否推送远端」，且 `preflight_ship.py` 返回 `READY` 且 `warnings` 为空（零 `local_base_ahead`、零 `stacked_branches`、零 `unreviewed_commits_after_review`、零遗留批注与未定稿附页）时，输出三块摘要后可直接执行交付。凡属 `release` 打标发版、存在任何预检告警或存在未审追加提交，一律停下复核待用户明确确认后再写库。
   - **拆提交后必复测**：若用户选择或手工拆分、改写提交历史，完成拆改后必须重新运行核心验证测试确认全绿，再执行合入或推送。

3. **按三档模式执行交付**：严格遵循用户拍板的模式与远端授权边界。

| 模式 | 固定执行步骤 | 失败与安全边界 |
| --- | --- | --- |
| `merge`（默认） | 切至主干执行 Squash 合并（若预检返回非空 `base_branch_worktree`，改在该主干工作树内执行合并，勿在当前工作树切主干；写 Conventional Commit 标题与三行「选了啥 / 毙了啥 / 为啥」动机；单条提交或用户要求保留粒度时用 `--ff-only`）-> 删除临时特性分支 -> 仅在获授时推送主干 | 主干已领先分叉或主干工作树存在未提交改动时立即停手并先同步清理；严禁 `--force` 强推或静默覆盖 |
| `release` | 若在特性分支则先按 `merge` 合入并同步预检列出的全部版本号文件（含根目录与一级子目录清单）-> 确认验证通过后打带注释标签 `vX.Y.Z`（若 `base_branch_worktree` 非空，在主干工作树内完成合入、改版本与打标）-> 按授权推送主干与标签 -> 若本机有 `gh` 且用户同意则运行 `gh release create vX.Y.Z --title "vX.Y.Z" --generate-notes` | 标签重名或版本号漏改时停在打标前；不自动维护 `CHANGELOG.md` |
| `pr` | 保持本地主干零修改 -> 按授权推送特性分支 -> 本机有 `gh` 时创建附带改动摘要、三行动机与实跑证据的 PR，否则输出 PR 标题与正文供手动粘贴 | 严禁直接修改受保护主干或推送非当前特性分支 |

4. **终态核验、Spec 回签与收尾**：核对 `git status --porcelain` 为空且主干、标签或 PR 指向预期提交。若本次携带 `Spec: <ref>`，由主会话运行 `scripts/preflight_ship.py --record-ship --spec <ref> --cwd . --shipped <最终SHA/Tag/PR> --note "<交付摘要>"` 回写底部交接区并将顶部状态同步为 `[!SUCCESS] 已交付`（严禁改动人类正文）。向用户汇报最终 SHA、标签或链接；若本轮经历返工或阻塞，提示按需运行 `/agy-dev:swarm-retro Spec: <8位id>`（无 Spec 时按需传会话短码）。

## On-Demand Scripts

- 每次执行合入、发版或 PR 交接前运行 `scripts/preflight_ship.py` 完成机械预检（支持 `--spec <ref>` 自动提取最新 `reviewed_sha` 与批注/附页告警），交付完成后按需加 `--record-ship` 回签 Spec（带 `PYTHONDONTWRITEBYTECODE=1 python3`）。

## Gotchas

- **严禁强推与改写远端历史**：任何情况下禁止使用 `--force` 或 `--force-with-lease` 覆盖共享主干与已发标签；检测到 `BASE_DIVERGED` 必须先在特性分支同步主干并复测。
- **审后追增与 Spec 告警必拦停**：检出未审提交、未消费 `> [!QUESTION]` 批注、未填 `TODO:`、未定稿 `draft_details` 或 `local_base_ahead` / `stacked_branches` 告警时，严禁套用免确认豁免，须停下确认。
- **远端推送与发版标签守边界**：未显式授权推送远端时默认停在本地；打 `vX.Y.Z` 单向门标签前须核对版本号文件全部同步且测试全绿。
- **跨会话发版零翻日志**：新会话执行交付仅读 Spec 与 Git 预检结果，严禁翻读原始 `transcript.jsonl`。
- **同会话重装后直读磁盘最新版**：在同一会话内更新或重装本地插件后，后续斜杠调用可能仍注入启动时缓存的正文；须先直读磁盘最新版 `SKILL.md` 或新开会话后再执行。
