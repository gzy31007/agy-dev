---
name: create-verification
description: "Probes a target repository, verifies runnable commands, and creates or incrementally updates a project-specific VERIFICATION.md review SOP for /agy-dev:to-spec and /agy-dev:swarm-run. 用于为项目新建或增量刷新专属验收与审查剧本（VERIFICATION.md）；勿用于直接修改业务源码、撰写通用编码规范或替代 /agy-dev:swarm-run 执行审查。"
disable-model-invocation: true
---

# create-verification · 项目专属验收与审查剧本

为目标项目创建或增量刷新精简可执行的 `VERIFICATION.md`，沉淀通用清单覆盖不到的启动方式、实跑冒烟路径、项目专属高风险不变量与豁免项，供 `/agy-dev:to-spec` 与 `/agy-dev:swarm-run` 自动加载。

## Workflow

1. **只读探测项目现状**：执行内置只读脚本扫描目标仓库（从本技能目录拼接绝对路径），识别项目形态、已有规范文档、候选命令、工作区脏状态与是否疑似外部客串仓。

```bash
python <create-verification-dir>/scripts/verify_sop.py probe --cwd .
```

2. **分流模式与落盘策略**：
   - 若工作区存在未提交改动，先温和提醒用户但不强行阻断。
   - 若根目录尚无 `VERIFICATION.md`，进入**首次创建模式**；若已存在，读取现有全文并进入**增量刷新模式**（对比命令失效、新增入口与结构漂移，强制保留人工维护的高风险不变量与豁免项）。
   - 自研仓库默认落盘至根目录 `VERIFICATION.md`；若检测到 `suspected_external` 或用户声明属于外部 PR 客串仓，提议写入根目录后追加至 `.git/info/exclude`，或写入用户指定路径，避免污染上游 PR。
3. **只读摸排与最小实跑验真**：
   - 按需阅读项目入口、测试与配置，聚焦项目专属验收内容；禁止重复搬运 `CODING_STANDARDS.md`、`DESIGN.md` 或通用故障清单。
   - 写盘前对可安全执行的构建、单测、lint 或只读健康检查做**最小实跑验真**（带超时保护，严禁修改真实业务数据）；依赖外部密钥、真实账号或人工环境的步骤显式标注前置条件，严禁臆造未验证命令。
4. **按模板起草与预览确认（此步零写盘）**：读取 `assets/verification-template.md` 组织 5 块核心骨架（启动与环境准备、快速机械门禁、核心业务冒烟与交互路径、项目专属高风险不变量、明确豁免项），按项目形态删减无关章节。首次创建展示完整草案与落盘路径，增量刷新展示变更摘要与保留项，等待用户明确确认后再写盘。
5. **落盘与确定性校验**：获确认后写入目标文件（客串模式按确认结果同步更新 `.git/info/exclude`），并运行内置校验脚本确认结构齐全、零占位符残留、零密钥或本机绝对路径泄露。

```bash
python <create-verification-dir>/scripts/verify_sop.py check --file VERIFICATION.md
```

## On-Demand Resources

- 首次起草或核对 5 块章节骨架时，读取 `assets/verification-template.md`。
- 执行项目探测与写盘后文档校验时，运行 `scripts/verify_sop.py`（纯标准库脚本，支持 `probe` 与 `check` 两个子命令）。

## Gotchas

- 严禁未经用户确认直接覆盖或新建 `VERIFICATION.md`，增量刷新严禁静默删掉人工补充的不变量与豁免项。
- 严禁把未实跑确认的启动或测试命令直接写成阻断门禁，缺少前置条件时须显式标出。
- 外部/客串仓库务必确认本地忽略路径，避免 `VERIFICATION.md` 意外混入上游 PR 提交。
