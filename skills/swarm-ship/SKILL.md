---
name: swarm-ship
description: "Runs deterministic preflight checks, presents a compact review brief, and executes safe branch merges, PR handoffs, or semantic-version releases after verification passes. 用于验证通过后将特性分支合入主干、提交 PR 或执行语义化版本发版；勿用于需求追问、编码实现、未验证的脏树合入或复盘分析。"
disable-model-invocation: true
---

# swarm-ship · AGY 原生合入与发版交付

承接 `/agy-dev:swarm-run` 或本地独立验证完成后的交付收口，保持无状态与零本地凭据写入。所有高风险写库、打标与远端推送动作均在预检通过并获用户明确拍板后执行。

## Workflow

1. **运行机械预检**：先执行零依赖预检脚本核查工作树、分支基线、主干分叉、敏感信息与标签冲突。若返回 `BLOCKED`（退出码 `2`），按 `blockers[].fix` 原样汇报并停手，严禁跳过预检。

```bash
python <swarm-ship-dir>/scripts/preflight_ship.py --cwd . --mode <merge|release|pr> [--base <主干>] [--tag vX.Y.Z]
```

2. **输出三块抽检摘要并一次拍板**：在改动主干或远端前，零写盘展示以下三块内容，并在回复正文直接列出带编号的具体可选项请用户一次性确认合并方式与是否推送远端（严禁仅留冒号或依赖外部弹窗组件；未获明确授权时默认仅本地落地）。

| 摘要块 | 必填内容 |
| --- | --- |
| `改动概览` | 目标模式、当前分支、目标主干、`HEAD` SHA、待交付文件清单；当预检 `local_base_ahead > 0` 时，须显式标注「本地主干先于远端 N 个提交，若授权推送将一并推出」；当 `stacked_branches` 非空时，须显式列出这些未合入主干的本地特性分支并提示本次交付会连带打包其提交 |
| `实跑证据` | 本次交付前通过的校验、构建与测试结果（含范围与结论） |
| `风险与回滚` | 可逆性评估（本地合入可逆、远端标签与 Release 难逆）与一条可执行回滚命令 |

若预检报出 `local_base_ahead > 0` 或非空 `stacked_branches` 警告，且用户回复未显式点名目标分支（尤其跨 `/compact` 或同条消息混发其他斜杠指令时），先用一句话复核待交付分支与连带范围，获明确确认后再执行合入与 `git push`。

3. **按三档模式执行交付**：严格遵循用户拍板的模式与远端授权边界。

| 模式 | 固定执行步骤 | 失败与安全边界 |
| --- | --- | --- |
| `merge`（默认） | 切至主干执行 Squash 合并（若预检返回非空 `base_branch_worktree`，改在该主干工作树内执行合并，勿在当前工作树切主干；写 Conventional Commit 标题与三行「选了啥 / 毙了啥 / 为啥」动机；单条提交或用户要求保留粒度时用 `--ff-only`）-> 删除临时特性分支 -> 仅在获授时推送主干 | 主干已领先分叉或主干工作树存在未提交改动时立即停手并先同步清理；严禁 `--force` 强推或静默覆盖 |
| `release` | 若在特性分支则先按 `merge` 合入并同步预检列出的全部版本号文件（含根目录与一级子目录清单）-> 确认验证通过后打带注释标签 `vX.Y.Z`（若 `base_branch_worktree` 非空，在主干工作树内完成合入、改版本与打标）-> 按授权推送主干与标签 -> 若本机有 `gh` 且用户同意则运行 `gh release create vX.Y.Z --title "vX.Y.Z" --generate-notes` | 标签重名或版本号漏改时停在打标前；不自动维护 `CHANGELOG.md` |
| `pr` | 保持本地主干零修改 -> 按授权推送特性分支 -> 本机有 `gh` 时创建附带改动摘要、三行动机与实跑证据的 PR，否则输出 PR 标题与正文供手动粘贴 | 严禁直接修改受保护主干或推送非当前特性分支 |

4. **终态核验与收尾**：核对 `git status --porcelain` 为空且主干、标签或 PR 指向预期提交，向用户汇报最终 SHA、标签或链接；若本轮研发经历返工或阻塞，提示按需运行 `/agy-dev:swarm-retro`。

## On-Demand Scripts

- 每次执行合入、发版或 PR 交接前必须运行 `scripts/preflight_ship.py` 完成机械预检。

## Gotchas

- **严禁强推或改写已推送历史**：任何情况下禁止使用 `--force` 或 `--force-with-lease` 覆盖共享主干与已发标签。
- **主干分叉先同步再复测**：检测到 `BASE_DIVERGED` 时立即停止合并，先在特性分支同步主干并重跑测试。
- **远端推送必须显式授权**：用户仅确认「合入」而未提及推送远端时，默认停在本地主干或本地标签并汇报推送命令。
- **双基线与叠枝先复核分支再写库**：预检存在 `local_base_ahead > 0` 或非空 `stacked_branches` 警告且用户回复未显式点名目标分支时，必须先用一句话确认目标分支，杜绝跨 `/compact` 或指令串写误合误推。
- **发版标签属单向门**：打 `vX.Y.Z` 标签前须先核对版本号文件已同步更新且所有测试全绿。
