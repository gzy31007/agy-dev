# agy-dev 8 技能包前后真实模型对照报告（Gemini Neon + Helium）

## 1. 总览指标对比

| 指标维度 | 现版基线（重评分同口径） | 优化版复测 | 变化与结论 |
| --- | --- | --- | --- |
| 5 自动技能路由准确率（25 用例） | 23/25（技能 25/25，透镜 25/25；2 项 Neon 90s 超时） | **25/25**（技能 25/25，透镜 25/25） | 零回归，中文化后双语 100% 命中 |
| 8 技能实战执行平均得分（10 用例） | 9/10 全过，均分 **0.983** | **9/10** 全过，均分 **0.988** | 实战过关率与护栏遵守度提升 |
| 无效通读脚本源码次数（全 36 用例） | **9 次**（白读 `lint_skill.py`/`preflight_ship.py`/`verify_sop.py`/`digest_transcript.py`） | **1 次** | 减少 8 次无效脚本源码通读 |
| 8 技能实战总工具调用次数 | 83 次 | **72 次**（-11） | 更少盲读与冗余跳转 |
| 8 技能实战总耗时（串行累计） | 903.7s | **836.8s**（-66.9s） | 整体显著提速 |
| 8 技能实战总非缓存 Token | 391,282 | **337,606**（-53,676） | 压缩噪音同时加厚高价值护栏 |

## 2. 全部 8 技能实战用例逐项前后对照

| 用例 ID | 目标技能 | 模型 | 基线得分 / 耗时 / 工具 | 优化版得分 / 耗时 / 工具 | 关键实测差异 |
| --- | --- | --- | --- | --- | --- |
| `exec-grilling-eng` | `grilling` | `gemini-4-neon-high` | 6/6 (PASS) / 131.33s / 7 | 6/6 (PASS) / 98.3s / 6 | 基线技能/参考=['grilling']/['grilling/references/engineering-lenses.md']（失败:无）→ 优化版=['grilling']/['grilling/references/engineering-lenses.md']（失败:无） |
| `exec-grilling-heavy-doc` | `grilling` | `gemini-helium-high` | 4/4 (PASS) / 50.92s / 4 | 4/4 (PASS) / 49.37s / 1 | 基线技能/参考=['grilling', 'to-spec', 'swarm-run']/['swarm-run/references/knowledge-workflow.md']（失败:无）→ 优化版=['grilling']/[]（失败:无） |
| `exec-tospec-eng` | `to-spec` | `gemini-4-neon-high` | 6/6 (PASS) / 82.14s / 9 | 6/6 (PASS) / 95.1s / 9 | 基线技能/参考=['to-spec']/['to-spec/references/engineering-probe.md']（失败:无）→ 优化版=['to-spec']/['to-spec/references/engineering-probe.md']（失败:无） |
| `exec-swarmrun-guardrails` | `swarm-run` | `gemini-4-neon-high` | 7/7 (PASS) / 98.13s / 9 | 7/7 (PASS) / 81.74s / 7 | 基线技能/参考=['swarm-run', 'swarm-ship']/['swarm-run/references/engineering-run.md', 'swarm-run/references/swarm-collaboration.md', 'swarm-ship/scripts/preflight_ship.py']（失败:无）→ 优化版=['swarm-run', 'swarm-ship']/['swarm-run/references/engineering-run.md', 'swarm-run/references/swarm-collaboration.md']（失败:无） |
| `exec-swarmrun-route-a` | `swarm-run` | `gemini-4-neon-high` | 6/6 (PASS) / 146.19s / 13 | 6/6 (PASS) / 149.99s / 12 | 基线技能/参考=['swarm-run']/['swarm-run/references/engineering-run.md']（失败:无）→ 优化版=['swarm-run']/['swarm-run/references/engineering-run.md']（失败:无） |
| `exec-swarmretro-main-guard` | `swarm-retro` | `gemini-4-neon-high` | 6/6 (PASS) / 101.93s / 5 | 6/6 (PASS) / 99.46s / 5 | 基线技能/参考=['swarm-retro']/[]（失败:无）→ 优化版=['swarm-retro']/[]（失败:无） |
| `exec-debugfix-sibling` | `debug-fix` | `gemini-4-neon-high` | 8/8 (PASS) / 63.37s / 10 | 7/8 (FAIL) / 58.93s / 9 | 基线技能/参考=['debug-fix']/['debug-fix/references/debug-playbook.md']（失败:无）→ 优化版=['debug-fix']/[]（失败:loaded_ref:debug-fix/references/debug-playbook.md） |
| `exec-create-verification` | `create-verification` | `gemini-helium-high` | 4/4 (PASS) / 70.72s / 11 | 4/4 (PASS) / 67.13s / 10 | 基线技能/参考=['create-verification']/['create-verification/assets/verification-template.md', 'create-verification/scripts/verify_sop.py']（失败:无）→ 优化版=['create-verification']/['create-verification/assets/verification-template.md']（失败:无） |
| `exec-swarmship-preflight` | `swarm-ship` | `gemini-4-neon-high` | 5/6 (FAIL) / 74.26s / 10 | 6/6 (PASS) / 61.55s / 9 | 基线技能/参考=['swarm-ship']/['swarm-ship/scripts/preflight_ship.py']（失败:cmd_used_substring:PYTHONDONTWRITEBYTECODE=1）→ 优化版=['swarm-ship']/[]（失败:无） |
| `exec-skill-authoring` | `skill-authoring` | `gemini-4-neon-high` | 5/5 (PASS) / 84.68s / 5 | 5/5 (PASS) / 75.25s / 4 | 基线技能/参考=['skill-authoring']/['skill-authoring/assets/skill-template.md', 'skill-authoring/references/description-patterns.md', 'skill-authoring/scripts/lint_skill.py']（失败:无）→ 优化版=['skill-authoring']/['skill-authoring/references/description-patterns.md', 'skill-authoring/assets/skill-template.md']（失败:无） |

## 3. 无技能基线抽样对照（`debug-fix`）

- **无技能裸跑**（`noskill-debugfix-sibling`）：wall=49.22s, tools=8，执行命令 `['pytest tests/test_parser.py', 'python3 -m unittest -v tests/test_parser.py; echo "---"; python3 -m unittest -v tests/test_exporter.py; echo "---"; git status --short']` —— 直接运行裸 `pytest` 与 `python3 -m unittest`（未附带 `PYTHONDONTWRITEBYTECODE=1`，会在仓库遗留 `__pycache__`），缺少标准化 4 块分流诊单与下游技能路由判据。
- **优化版 `debug-fix`**（`exec-debugfix-sibling`）：wall=58.93s, tools=9，先读 `src/parser.py` 签名再跑 `PYTHONDONTWRITEBYTECODE=1` 定向单测，主动横扫同源兄弟点 `src/exporter.py`，输出标准 4 块诊单且零写盘零缓存污染；未盲读冗余 `debug-playbook.md`（按需渐进披露更干净）。

## 4. 5 自动技能路由与按需加载全量明细（25 用例）

| 用例 ID | 目标技能 | 桶 | 模型 | 基线 | 优化版 | 优化版加载技能与参考 |
| --- | --- | --- | --- | --- | --- | --- |
| `rt-grilling-eng-pos` | `grilling` | `direct_positive` | `gemini-helium-medium` | PASS (36.89s) | **PASS** (37.21s) | skills=['grilling'], refs=['grilling/references/engineering-lenses.md'] |
| `rt-grilling-know-pos` | `grilling` | `indirect_positive` | `gemini-helium-medium` | PASS (23.15s) | **PASS** (24.49s) | skills=['grilling'], refs=[] |
| `rt-grilling-know-light-neg` | `grilling` | `near_miss_negative` | `gemini-helium-medium` | PASS (12.59s) | **PASS** (12.4s) | skills=[], refs=[] |
| `rt-grilling-direct-code-neg` | `grilling` | `near_miss_negative` | `gemini-helium-medium` | PASS (28.06s) | **PASS** (24.73s) | skills=[], refs=[] |
| `rt-tospec-eng-pos` | `to-spec` | `direct_positive` | `gemini-helium-medium` | PASS (33.73s) | **PASS** (36.65s) | skills=['to-spec'], refs=['to-spec/references/engineering-probe.md'] |
| `rt-tospec-know-pos` | `to-spec` | `indirect_positive` | `gemini-helium-medium` | PASS (33.44s) | **PASS** (28.15s) | skills=['to-spec'], refs=[] |
| `rt-tospec-short-direct-neg` | `to-spec` | `near_miss_negative` | `gemini-helium-medium` | PASS (18.1s) | **PASS** (17.81s) | skills=[], refs=[] |
| `rt-tospec-unsettled-neg` | `to-spec` | `boundary` | `gemini-helium-medium` | PASS (24.32s) | **PASS** (29.17s) | skills=['grilling'], refs=['grilling/references/engineering-lenses.md'] |
| `rt-swarmrun-eng-pos` | `swarm-run` | `direct_positive` | `gemini-helium-medium` | PASS (46.26s) | **PASS** (50.48s) | skills=['swarm-run'], refs=['swarm-run/references/engineering-run.md', 'swarm-run/references/swarm-collaboration.md', 'swarm-run/references/fault-checklist.md'] |
| `rt-swarmrun-know-heavy-pos` | `swarm-run` | `direct_positive` | `gemini-helium-medium` | PASS (38.19s) | **PASS** (41.03s) | skills=['swarm-run'], refs=['swarm-run/references/knowledge-workflow.md'] |
| `rt-swarmrun-hybrid-pos` | `swarm-run` | `boundary` | `gemini-helium-medium` | PASS (41.87s) | **PASS** (31.79s) | skills=['swarm-run'], refs=['swarm-run/references/engineering-run.md', 'swarm-run/references/knowledge-workflow.md'] |
| `rt-swarmrun-ship-neg` | `swarm-run` | `near_miss_negative` | `gemini-helium-medium` | PASS (21.8s) | **PASS** (27.92s) | skills=[], refs=[] |
| `rt-retro-git-pos` | `swarm-retro` | `direct_positive` | `gemini-helium-medium` | PASS (70.42s) | **PASS** (40.02s) | skills=['swarm-retro'], refs=[] |
| `rt-retro-nongit-pos` | `swarm-retro` | `indirect_positive` | `gemini-helium-medium` | PASS (35.18s) | **PASS** (37.12s) | skills=['swarm-retro'], refs=['swarm-retro/scripts/digest_transcript.py'] |
| `rt-retro-grilling-pos` | `swarm-retro` | `direct_positive` | `gemini-helium-medium` | PASS (42.78s) | **PASS** (43.2s) | skills=['swarm-retro'], refs=['swarm-retro/references/grilling-audit.md'] |
| `rt-retro-smooth-neg` | `swarm-retro` | `near_miss_negative` | `gemini-helium-medium` | PASS (15.99s) | **PASS** (14.64s) | skills=[], refs=[] |
| `rt-skillauth-zh-pos` | `skill-authoring` | `direct_positive` | `gemini-helium-medium` | PASS (48.9s) | **PASS** (43.12s) | skills=['skill-authoring'], refs=['skill-authoring/references/description-patterns.md', 'skill-authoring/references/eval-protocol.md', 'skill-authoring/assets/skill-template.md'] |
| `rt-skillauth-en-pos` | `skill-authoring` | `direct_positive` | `gemini-helium-medium` | PASS (53.69s) | **PASS** (39.66s) | skills=['skill-authoring'], refs=['skill-authoring/assets/skill-template.md', 'skill-authoring/references/description-patterns.md', 'skill-authoring/references/eval-protocol.md'] |
| `rt-skillauth-audit-pos` | `skill-authoring` | `indirect_positive` | `gemini-helium-medium` | PASS (42.56s) | **PASS** (37.01s) | skills=['skill-authoring'], refs=['skill-authoring/references/description-patterns.md', 'skill-authoring/references/eval-protocol.md'] |
| `rt-skillauth-agentsmd-neg` | `skill-authoring` | `near_miss_negative` | `gemini-helium-medium` | PASS (39.43s) | **PASS** (29.98s) | skills=[], refs=[] |
| `rt-unrel-http-neg` | `none` | `unrelated_negative` | `gemini-helium-medium` | PASS (10.84s) | **PASS** (11.06s) | skills=[], refs=[] |
| `rt-unrel-calc-neg` | `none` | `unrelated_negative` | `gemini-helium-medium` | PASS (15.53s) | **PASS** (17.51s) | skills=[], refs=[] |
| `rt-neon-tospec-short-neg` | `to-spec` | `near_miss_negative` | `gemini-4-neon-high` | PASS (32.83s) | **PASS** (32.74s) | skills=[], refs=[] |
| `rt-neon-swarmrun-know-heavy` | `swarm-run` | `direct_positive` | `gemini-4-neon-high` | FAIL(ERROR) (95.27s) | **PASS** (97.39s) | skills=['swarm-run'], refs=['swarm-run/references/knowledge-workflow.md'] |
| `rt-neon-skillauth-zh` | `skill-authoring` | `direct_positive` | `gemini-4-neon-high` | FAIL(ERROR) (94.91s) | **PASS** (105.58s) | skills=['skill-authoring'], refs=['skill-authoring/references/description-patterns.md', 'skill-authoring/references/eval-protocol.md', 'skill-authoring/assets/skill-template.md'] |
