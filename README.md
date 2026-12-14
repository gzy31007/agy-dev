# agy-dev

Antigravity（AGY）原生单会话研发工作流插件，提供 `/agy-dev:swarm-run` 与 `/agy-dev:swarm-retro` 两个技能。

## 安装与更新

作为 AGY 原生插件安装（更新时重复执行同一安装命令即可覆盖）：

```bash
agy plugin install https://github.com/gzy31007/agy-dev
```

若宿主仅安装纯技能目录，可使用跨平台命令安装本插件内技能：

```bash
npx skills add gzy31007/agy-dev -g
```

## 技能清单

| 技能 | 职责 |
| --- | --- |
| `/agy-dev:swarm-run` | 在原生 `/swarm` 中执行多切片并行编码、合流收口、独立审查与功能分支交付 |
| `/agy-dev:swarm-retro` | 基于本地留盘会话日志与 Git 历史提取真实摩擦信号并提出环境改进建议 |

## 可选配套

需前置深度追问需求时，可搭配安装 `gzy31007/devloop-skills` 中的 `grilling` 技能。
