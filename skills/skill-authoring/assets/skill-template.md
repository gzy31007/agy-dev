---
name: replace-with-kebab-case
description: "Performs <concrete action> on <specific input> to produce <output>. 用于<具体触发场景与关键词>；勿用于<最易混淆的邻近排除任务>。"
# 可选（仅在目标宿主支持且涉及破坏性或外部副作用时开启）：
# disable-model-invocation: true
---

# <技能名称> · <一句话定位>

## Workflow

1. 从用户请求或当前工作区识别必选输入（安全前提下写明默认项）。
2. 按团队单一默认规范执行核心流程。
3. 交付前执行验证核对（如存在校验脚本，运行 `PYTHONDONTWRITEBYTECODE=1 python3 <skill-dir>/scripts/<validator>.py <target>` 并修复全部报错）。
4. 按约定结构输出交付摘要（若配套固定模板，按需读取 `assets/<template>.md`；无模板文件时删除本括号说明）。

## On-Demand Resources

- 仅当<明确分支触发条件>时，读取 `references/<detail>.md`（无参考文件时删除本节）。

## Gotchas

- <仅记录真实运行中反复出现的私有陷阱、易错接口、校验顺序或人工纠偏结论。>
