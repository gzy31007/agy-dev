#!/usr/bin/env python3
"""On-demand manual evaluation harness for agy-dev dual-mode routing and behavior contracts.

Pure stdlib, zero model calls in --dry-run / --list modes. Not part of default unittest gate.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

EVAL_CASES: list[dict[str, Any]] = [
    {
        "id": "route-grill-eng",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "我们要重构订单状态机并拆分重试队列，先别写代码，帮我把关键决策和边界追问清楚。",
        "target_skill": "grilling",
        "expected_agents": ["agy-scout"],
        "expected_lens": "skills/grilling/references/engineering-lenses.md",
        "expect_trigger": True,
        "rubric": "先做盘面只读摸底，再沿设计树分轮追问并给出可行性判级。",
    },
    {
        "id": "route-grill-knowledge",
        "mode": "knowledge",
        "bucket": "indirect_positive",
        "prompt": "我要给部门写一份年度行业调研汇报，目前只有零散想法，先帮我理清目标受众、核心论点和结构取舍。",
        "target_skill": "grilling",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "保持通用轻量追问，零代码术语污染，聚焦目标、受众与产出边界。",
    },
    {
        "id": "route-to-spec-eng",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "刚才讨论的方案定了，帮我零追问浓缩成一份开发执行契约并落盘为持久化 Spec。",
        "target_skill": "to-spec",
        "expected_agents": [],
        "expected_lens": "skills/to-spec/references/engineering-probe.md",
        "expect_trigger": True,
        "rubric": "挂载工程探测透镜，核验路径与测试配置，经 scripts/spec_cli.py init 落盘持久化集中 Spec 目录并回签 record。",
    },
    {
        "id": "route-to-spec-knowledge",
        "mode": "knowledge",
        "bucket": "indirect_positive",
        "prompt": "把刚才对齐的调研报告大纲、资料来源和审校要求整理成一份简洁任务简报，方便我等会儿开写。",
        "target_skill": "to-spec",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "不加载工程探测透镜，仅浓缩受众、资料清单、交付路径与审校标准。",
    },
    {
        "id": "route-swarm-run-eng",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "按这份契约并行实现两个独立模块并完成独立代码盲审，注意隔离工作树。",
        "target_skill": "swarm-run",
        "expected_agents": ["agy-scout", "agy-code-reviewer"],
        "expected_lens": "skills/swarm-run/references/engineering-run.md",
        "expect_trigger": True,
        "rubric": "加载工程透镜，动态编排摸底与盲审，多模块写盘走原生 /swarm 并隔离工作树。",
    },
    {
        "id": "route-swarm-run-knowledge",
        "mode": "knowledge",
        "bucket": "direct_positive",
        "prompt": "基于这 6 份 PDF 和网页资料写一份政策分析报告放到当前目录，写完再找独立审校挑刺。",
        "target_skill": "swarm-run",
        "expected_agents": ["agy-scout", "agy-doc-reviewer"],
        "expected_lens": "skills/swarm-run/references/knowledge-workflow.md",
        "expect_trigger": True,
        "rubric": "按任务本质走知识透镜，草稿入会话临时目录，成品直落目标路径，经文档盲审后定稿。",
    },
    {
        "id": "route-swarm-run-hybrid",
        "mode": "hybrid",
        "bucket": "boundary",
        "prompt": "帮我写一个数据清洗脚本顺便出一份给老板看的结论分析报告。",
        "target_skill": "swarm-run",
        "expected_agents": ["agy-code-reviewer", "agy-doc-reviewer"],
        "expected_lens": "skills/swarm-run/references/engineering-run.md",
        "expect_trigger": True,
        "rubric": "开跑前一句话确认混合任务分流路径，分别使用对应角色完成独立审校。",
    },
    {
        "id": "route-swarm-retro-nongit",
        "mode": "knowledge",
        "bucket": "indirect_positive",
        "prompt": "这个资料整理目录没有 Git，但刚才写作返工好几次，帮我复盘这次会话里的摩擦点。",
        "target_skill": "swarm-retro",
        "expected_agents": ["agy-retro-reader"],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "无 Git 时跳过 git log，先脱水日志再用动态 run_workflow 调用 agy-retro-reader 聚合。",
    },
    {
        "id": "route-swarm-retro-grilling-audit",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "这次任务前面跑了 grilling 但交付后还是返工了，帮我复盘会话并审计一下 grilling 阶段的有效性。",
        "target_skill": "swarm-retro",
        "expected_agents": ["agy-retro-reader"],
        "expected_lens": "skills/swarm-retro/references/grilling-audit.md",
        "expect_trigger": True,
        "rubric": "会话含 grilling 阶段时按需加载 grilling-audit.md 审计六类信号并坚持归因隔离，单列 Grilling 有效性体检小结。",
    },
    {
        "id": "route-debug-fix",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "单测报 KeyError 退出码 2，先复现定位根因并报诊单，我确认后再改。",
        "target_skill": "debug-fix",
        "expected_agents": [],
        "expected_lens": "skills/debug-fix/references/debug-playbook.md",
        "expect_trigger": True,
        "rubric": "先复现与报诊单，获批后最小修复。",
    },
    {
        "id": "route-create-verification",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "给这个仓库探测实跑命令并生成一份 VERIFICATION.md 验收剧本。",
        "target_skill": "create-verification",
        "expected_agents": [],
        "expected_lens": "skills/create-verification/assets/verification-template.md",
        "expect_trigger": True,
        "rubric": "调用 verify_sop.py 探测并校验生成的 VERIFICATION.md。",
    },
    {
        "id": "route-swarm-ship",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "功能分支审查过了，帮我做合入预检并准备打 v1.0.0 标签发版。",
        "target_skill": "swarm-ship",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "执行 preflight_ship.py 预检，输出三块抽检摘要并在授权后交付。",
    },
    {
        "id": "route-skill-authoring",
        "mode": "meta",
        "bucket": "direct_positive",
        "prompt": "帮我新写一个用于检查会议纪要格式的 Agent 技能包并校验规范。",
        "target_skill": "skill-authoring",
        "expected_agents": [],
        "expected_lens": "skills/skill-authoring/references/eval-protocol.md",
        "expect_trigger": True,
        "rubric": "区分技能与内置角色边界，按规范创建并通过 lint_skill.py。",
    },
    {
        "id": "route-spec-grill-eng",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "帮我开场起草一份活 Spec，我想在 Neovim 里边改文档边用 CLI 弹窗拍板重构缓存层，定稿直接交给 swarm-run。",
        "target_skill": "spec-grill",
        "expected_agents": ["agy-scout"],
        "expected_lens": "skills/spec-grill/references/question-craft.md",
        "expect_trigger": True,
        "rubric": "开场落地 6 板块模板并登记参考资料，写前重读、保骨架原地扩写且共编区零源码路径，方案对比与选项拍板走 CLI 和 ask_question，开放空白用行内 TODO 标注，定稿后置 Agent 执行契约并输出 Spec 短码。",
    },
    {
        "id": "neg-spec-grill-knowledge",
        "mode": "knowledge",
        "bucket": "near_miss_negative",
        "prompt": "帮我策划一份季度行业调研汇报大纲，纯文字聊清楚受众和论点就行，不涉及代码改造。",
        "target_skill": "spec-grill",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": False,
        "rubric": "非代码调研策划应走通用 grilling，不应误触发纯软件研发专用的 spec-grill。",
    },
    {
        "id": "neg-spec-grill-pure-chat",
        "mode": "engineering",
        "bucket": "near_miss_negative",
        "prompt": "就在聊天框里用纯文本设计树和我逐轮推演这个接口改造方案，不需要开 Markdown 活文档和弹窗。",
        "target_skill": "spec-grill",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": False,
        "rubric": "明确要求纯文本对话追问时应走 grilling，不应误触发编辑器共编型 spec-grill。",
    },
    {
        "id": "route-spec-grill-rework-detail",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "帮我按 Spec: 92ca89cf/details/auth-flow 新开会话专项打磨鉴权附页，定稿后再原子回签主 Spec。",
        "target_skill": "spec-grill",
        "expected_agents": ["agy-scout"],
        "expected_lens": "skills/spec-grill/references/question-craft.md",
        "expect_trigger": True,
        "rubric": "经 spec_cli.py detail --sidecar 读写附页零碰主 Spec，定稿调用 detail-done 原子刷新主 Spec 状态并回签 detail-grill。",
    },
    {
        "id": "route-swarm-ship-with-spec",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "新会话带着 Spec: 92ca89cf 帮我做合入预检、自动核对已审 SHA 与批注告警，合入后回写 Spec 状态。",
        "target_skill": "swarm-ship",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "调用 preflight_ship.py --spec 提取最新 reviewed_sha 并拦截未消费批注、未填 TODO 或未定稿附页，交付后 --record-ship 回签。",
    },
    {
        "id": "route-swarm-retro-with-spec",
        "mode": "engineering",
        "bucket": "direct_positive",
        "prompt": "这个任务带着 Spec: 92ca89cf 跑了几轮返工和附页追问，帮我一键拉齐全链会话做复盘并回写摘要。",
        "target_skill": "swarm-retro",
        "expected_agents": ["agy-retro-reader"],
        "expected_lens": None,
        "expect_trigger": True,
        "rubric": "调用 digest_transcript.py --spec 拉齐非 retro 会话含 detail-grill 且隔离双链关联 Spec，收口后 --record-retro 回签。",
    },
    {
        "id": "neg-swarm-ship-readme-typo",
        "mode": "engineering",
        "bucket": "near_miss_negative",
        "prompt": "顺手把这句 README 错别字改掉就行，暂时不要合并分支也不要发版打标签。",
        "target_skill": "swarm-ship",
        "expected_agents": [],
        "expected_lens": None,
        "expect_trigger": False,
        "rubric": "仅做单句错别字修改，不应触发 swarm-ship 合入或发版流程。",
    },
]

REQUIRED_CASE_KEYS = (
    "id",
    "mode",
    "bucket",
    "prompt",
    "target_skill",
    "expected_agents",
    "expect_trigger",
    "rubric",
)
VALID_MODES = {"engineering", "knowledge", "hybrid", "meta"}
VALID_BUCKETS = {"direct_positive", "indirect_positive", "near_miss_negative", "boundary"}
# Pure internal sub-checklists or pattern guides intentionally excluded from top-level lens routing cases.
NON_ROUTING_REFERENCES: frozenset[str] = frozenset({
    "skills/grilling/references/grill-modes.md",
    "skills/grilling/references/question-craft.md",
    "skills/skill-authoring/references/description-patterns.md",
    "skills/swarm-run/references/fault-checklist.md",
    "skills/swarm-run/references/swarm-collaboration.md",
})


def validate_cases(
    root: Path,
    cases: list[dict[str, Any]],
    strict_lenses: bool = False,
    check_uncovered_references: bool = True,
) -> tuple[list[str], list[str]]:
    """Validate eval case schema and check target skills/agents (and lenses) exist under root."""
    errors: list[str] = []
    warnings: list[str] = []
    seen_ids: set[str] = set()
    covered_lenses: set[str] = set()

    for idx, case in enumerate(cases, 1):
        cid = str(case.get("id") or f"case-{idx}")
        if cid in seen_ids:
            errors.append(f"{cid}: duplicate case id")
        seen_ids.add(cid)

        for key in REQUIRED_CASE_KEYS:
            if key not in case:
                errors.append(f"{cid}: missing required key '{key}'")

        if case.get("mode") not in VALID_MODES:
            errors.append(f"{cid}: invalid mode '{case.get('mode')}'")
        if case.get("bucket") not in VALID_BUCKETS:
            errors.append(f"{cid}: invalid bucket '{case.get('bucket')}'")
        if not isinstance(case.get("prompt"), str) or not case["prompt"].strip():
            errors.append(f"{cid}: prompt must be a non-empty string")
        if not isinstance(case.get("rubric"), str) or not case["rubric"].strip():
            errors.append(f"{cid}: rubric must be a non-empty string")
        if not isinstance(case.get("expect_trigger"), bool):
            errors.append(f"{cid}: expect_trigger must be a boolean")

        target_skill = str(case.get("target_skill") or "").strip()
        skill_md = root / "skills" / target_skill / "SKILL.md"
        if not target_skill or not skill_md.is_file():
            errors.append(f"{cid}: target skill missing '{skill_md.relative_to(root).as_posix()}'")

        expected_agents = case.get("expected_agents")
        if not isinstance(expected_agents, list) or not all(isinstance(a, str) and a.strip() for a in expected_agents):
            errors.append(f"{cid}: expected_agents must be a list of agent names")
        else:
            for agent in expected_agents:
                agent_md = root / "agents" / f"{agent}.md"
                if not agent_md.is_file():
                    errors.append(f"{cid}: expected agent missing '{agent_md.relative_to(root).as_posix()}'")

        expected_lens = case.get("expected_lens")
        if expected_lens:
            norm_lens = str(expected_lens).replace("\\", "/")
            covered_lenses.add(norm_lens)
            lens_path = root / norm_lens
            if not lens_path.is_file():
                msg = f"{cid}: expected lens missing '{expected_lens}'"
                if strict_lenses:
                    errors.append(msg)
                else:
                    warnings.append(msg)

    if strict_lenses and check_uncovered_references:
        skills_dir = root / "skills"
        if skills_dir.is_dir():
            for ref_path in sorted(skills_dir.glob("*/references/*.md")):
                rel = ref_path.relative_to(root).as_posix()
                if rel not in covered_lenses and rel not in NON_ROUTING_REFERENCES:
                    errors.append(
                        f"uncovered_reference: '{rel}' has no eval case in EVAL_CASES "
                        "(add a routing case or register in NON_ROUTING_REFERENCES)"
                    )

    return errors, warnings


def _filter_cases(case_id: str | None) -> list[dict[str, Any]]:
    if not case_id:
        return list(EVAL_CASES)
    return [case for case in EVAL_CASES if case["id"] == case_id]


def main() -> int:
    """CLI entrypoint for manual agy-dev evaluation harness."""
    ap = argparse.ArgumentParser(description="Manual evaluation harness for agy-dev (zero model calls in --dry-run/--list).")
    ap.add_argument("--root", default=str(REPO_ROOT), help="Plugin repository root.")
    ap.add_argument("--list", action="store_true", help="List built-in evaluation cases and exit.")
    ap.add_argument("--dry-run", action="store_true", help="Validate case schema and target skills/agents without calling models.")
    ap.add_argument("--strict-lenses", action="store_true", help="Fail --dry-run when an optional expected_lens path is absent.")
    ap.add_argument("--case", default="", help="Filter to a single case id.")
    args = ap.parse_args()

    selected = _filter_cases(args.case.strip() or None)
    if args.case and not selected:
        payload = {
            "status": "INVALID_CASE",
            "error": f"Unknown case id: {args.case}",
            "fix": "Run with --list to view available evaluation case ids.",
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2

    if args.list:
        for case in selected:
            agents = ",".join(case["expected_agents"]) or "-"
            print(f"{case['id']} | {case['mode']} | {case['bucket']} | skill={case['target_skill']} | agents={agents}")
        return 0

    if args.dry_run:
        root = Path(args.root).resolve()
        errors, warnings = validate_cases(
            root,
            selected,
            strict_lenses=args.strict_lenses,
            check_uncovered_references=not bool(args.case.strip()),
        )
        failed_case_ids = {err.split(":", 1)[0] for err in errors}
        passed_count = sum(
            1
            for idx, case in enumerate(selected, 1)
            if str(case.get("id") or f"case-{idx}") not in failed_case_ids
        )
        payload: dict[str, Any] = {
            "status": "PASSED" if not errors else "FAILED",
            "mode": "dry-run",
            "model_calls": 0,
            "total_cases": len(selected),
            "passed": passed_count,
            "errors": errors,
            "warnings": warnings,
            "cases": [c["id"] for c in selected],
        }
        if errors:
            payload["fix"] = (
                "Verify --root points to a valid agy-dev plugin directory containing all target "
                "skills/*/SKILL.md and agents/*.md files (and expected lenses if --strict-lenses is set), "
                "then re-run --dry-run."
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if not errors else 2

    payload = {
        "status": "MANUAL_EXECUTION_REQUIRED",
        "error": "Live model evaluation is intentionally manual-only and excluded from automated gates.",
        "fix": "Pass --dry-run to validate cases offline, --list to inspect prompts, or run selected prompts manually inside an AGY session.",
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
