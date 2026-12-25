---
name: create-verification
description: "Probes a target repository, verifies runnable commands, and creates or incrementally updates a project-specific VERIFICATION.md review SOP for /agy-dev:to-spec and /agy-dev:swarm-run. 用于为项目新建或增量刷新专属验收与审查剧本（VERIFICATION.md）；勿用于直接修改业务源码、撰写通用编码规范或替代 /agy-dev:swarm-run 执行审查。"
disable-model-invocation: true
---

# create-verification · 项目专属验收与审查剧本

为目标项目创建或增量刷新精简可执行的 `VERIFICATION.md`，沉淀通用清单覆盖不到的机械门禁、实跑冒烟路径、项目专属高风险不变量与豁免项，供 `/agy-dev:to-spec` 与 `/agy-dev:swarm-run` 自动加载。

## Workflow

1. **只读探测项目现状**：执行内置只读脚本扫描目标仓库（从本技能目录拼接绝对路径），识别项目形态、可用工具链与解释器、已有规范文档、候选命令、工作区脏状态与 `suspected_external` 标记，全程保持仓库只读。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 <create-verification-dir>/scripts/verify_sop.py probe --cwd .
```

2. **分流模式、落盘策略与复杂度路由**：
   - **脏工作区提醒**：若目标仓库存在未提交改动，先温和提醒用户并说明当前脏文件数量，无须强行阻断。
   - **创建与刷新分流**：根目录无 `VERIFICATION.md` 时进入**首次创建模式**；若存在则读取全文并进入**增量刷新模式**（核对失效命令、新增入口与结构漂移，强制保留人工维护的高风险不变量与豁免项）。
   - **自研与客串落盘**：自研仓库默认落盘至根目录 `VERIFICATION.md`；若 `suspected_external` 为真（存在 `upstream` 远端或 `.git/info/exclude` 含 `VERIFICATION.md`）或用户声明为外部 PR 客串仓，提议写入根目录后追加至 `.git/info/exclude`，或写入用户指定路径。
   - **按复杂度分流的有界 `grilling` 协同**：
     - **简单项目或增量刷新**（快车道）：直接自动摸排实跑并起草，在预览正文显式标出「靠代码推测的不变量与豁免项」请用户核对，并在确认选项中提供「先切换验收聚焦版 `grilling` 深聊再定稿」入口。
     - **复杂业务项目、存在明显业务盲区或用户主动要求深聊**：先启动「验收聚焦版 `grilling`」，仅复用设计树分层追问与反例检验，收敛核心冒烟边界、项目专属高风险不变量、敏感环境前置条件与明确豁免项；**显式跳过**可行性红黄绿判级、开源轮子调研与 UI/3D Prototype。

3. **只读摸排与卫生实跑验真**：
   - 按需阅读项目入口、测试、脚本与构建配置，聚焦运行态验收内容。
   - **引用而不抄写既有规范**：仓库已有 `CODING_STANDARDS.md`、`DESIGN.md`、`GLOSSARY.md`、`.agents/rules/*` 等规范文档时，仅引用其路径与职责边界，禁止整段重复搬运规范条款。
   - **卫生实跑验真**：对可安全执行的构建、静态检查、单测与只读探测做最小实跑验真（带超时保护，严禁改动真实业务数据）；运行 Python 命令附带 `PYTHONDONTWRITEBYTECODE=1`，写盘前确认未在目标仓库遗留 `__pycache__` 或临时缓存。依赖外部密钥、真实账号或人工环境的步骤显式标注前置条件，严禁臆造未验证命令。

4. **起草与同屏预览确认**（未获确认前零写盘）：
   - 按需读取 `assets/verification-template.md` 参照 3 必选 + 2 可选章节骨架与完整相对路径命令写法起草（机械门禁与反向拦截冒烟分开书写，反向冒烟显式标明预期拦截条件与非零退出码）。
   - **同屏正文预览硬规范**：向用户请求写入确认时，必须在**同一条可见回复正文**中输出完整草案（首次创建）或变更摘要与保留项（增量刷新），并单列「靠代码推测的不变量与豁免项」供核对；严禁仅调用提问弹窗而省略正文预览，未获明确确认前严禁写入 `VERIFICATION.md`。

5. **写盘、双校验与收尾交接**：
   - 仅在获得用户明确确认后写入目标文件（客串模式按确认结果同步更新 `.git/info/exclude`），并检查工作区未新增额外临时缓存。
   - **写盘后双校验**：
     1. 运行内置校验脚本确认必选 3 块齐全、机械门禁代码块非空、零占位符残留、零密钥或本机绝对路径泄露：
     ```bash
     PYTHONDONTWRITEBYTECODE=1 python3 <create-verification-dir>/scripts/verify_sop.py check --file VERIFICATION.md
     ```
     2. 若第 1 步探测到目标仓库自有机械或文档门禁（如插件校验、Markdown/lint 检查），补充执行对应门禁确认新写入的 `VERIFICATION.md` 通过全仓校验。
   - **收尾交接**：双校验全部通过后，向用户汇报简洁 Git 状态（当前分支、自研或客串模式、未提交变动清单），并提供快捷后续选项（本地提交 / 加入 `.git/info/exclude` / 暂不处理）；严禁擅自提交或执行 `git push`。

## On-Demand Resources

- 起草或核对 3 必选 + 2 可选章节骨架与写法示范时，读取 `assets/verification-template.md`。
- 执行项目探测与写盘后文档校验时，直接运行 `scripts/verify_sop.py`（纯标准库脚本，提供 `probe` 与 `check` 子命令，无须通读源码）。

## Gotchas

- **预览与确认缺一不可**：未获用户明确确认前严禁新建或覆盖 `VERIFICATION.md`，向用户请求确认时必先同屏展示完整草案；增量刷新严禁静默删掉人工维护的不变量与豁免项。
- **严防未验真命令与混写退出码**：严禁把未实跑确认的命令写成阻断门禁，也严禁把预期非零退出码的反向拦截冒烟混入退出码为 0 的快速机械门禁块。
- **客串隔离与零越权提交**：外部 PR 客串仓务必确认 `.git/info/exclude` 忽略策略防止混入上游提交；写盘双校验完成后即停手，严禁自动 `git commit` 或 `git push`。
