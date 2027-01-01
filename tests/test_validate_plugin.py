#!/usr/bin/env python3
"""Unit and contract tests for validate_plugin.py, agents/, eval_runner.py, and repo layout."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "validate_plugin.py"
EVAL_RUNNER_SCRIPT = REPO_ROOT / "scripts" / "eval_runner.py"
SCRIPTS_DIR = REPO_ROOT / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import validate_plugin  # noqa: E402

EXPECTED_SKILLS = {
    "create-verification",
    "debug-fix",
    "grilling",
    "skill-authoring",
    "spec-grill",
    "swarm-retro",
    "swarm-run",
    "swarm-ship",
    "to-spec",
}
EXPECTED_AGENTS = {
    "agy-scout",
    "agy-code-reviewer",
    "agy-doc-reviewer",
    "agy-retro-reader",
}
VALID_AGENT_TOOLS = {
    "agy-scout": "[read_file, search_web]",
    "agy-code-reviewer": "[read_file, run_command, manage_task]",
    "agy-doc-reviewer": "[read_file, search_web]",
    "agy-retro-reader": "[read_file]",
}


def _run_py(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _agent_md(name: str, tools: str, *, desc: str | None = None, subagent: str = "true", main_agent: str = "false", extra: str = "", body: str = "只读执行并输出结构化结论。\n") -> str:
    desc_line = f'description: "用于 {name} 职责验证，禁止写盘。"\n' if desc is None else f"description: {desc}\n"
    return (
        "---\n"
        f"name: {name}\n"
        f"{desc_line}"
        f"subagent: {subagent}\n"
        f"mainAgent: {main_agent}\n"
        f"tools: {tools}\n"
        f"{extra}"
        "---\n\n"
        f"# {name}\n\n"
        f"{body}"
    )


def _create_valid_plugin(root: Path) -> None:
    (root / "plugin.json").write_text(
        json.dumps({
            "name": "demo-plugin",
            "version": "1.0.0",
            "description": "Demo plugin for validator unit tests.",
            "repository": "https://example.com/demo/plugin",
            "license": "MIT",
        }),
        encoding="utf-8",
    )
    (root / ".gitattributes").write_text("* text=auto eol=lf\n", encoding="utf-8")
    agent_list = ", ".join(sorted(VALID_AGENT_TOOLS))
    (root / "README.md").write_text(
        f"# demo-plugin\n\nIncludes `demo-skill` and agents: {agent_list}.\n",
        encoding="utf-8",
    )
    sdir = root / "skills" / "demo-skill"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        'description: "用于演示校验流程并输出结构化摘要，当测试需要最小合法技能包时触发，勿用于业务开发。"\n'
        "---\n\n"
        "# Demo Skill\n\n"
        "按需执行演示步骤并返回结论。\n",
        encoding="utf-8",
    )
    adir = root / "agents"
    adir.mkdir()
    for name, tools in VALID_AGENT_TOOLS.items():
        (adir / f"{name}.md").write_text(_agent_md(name, tools), encoding="utf-8")


class ValidatePluginUnitTests(unittest.TestCase):
    def test_valid_minimal_fixture_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertEqual(errors, [])

    def test_readonly_agent_with_edit_or_write_tool_rejected(self) -> None:
        for agent_name in ("agy-scout", "agy-code-reviewer", "agy-doc-reviewer", "agy-retro-reader"):
            for bad_tool in ("edit_file", "write_file"):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    _create_valid_plugin(root)
                    (root / "agents" / f"{agent_name}.md").write_text(
                        _agent_md(agent_name, f"[read_file, {bad_tool}]"),
                        encoding="utf-8",
                    )
                    errors = validate_plugin.validate_repo(root, skip_agy=True)
                    self.assertTrue(
                        any(agent_name in e and bad_tool in e for e in errors),
                        f"Expected {bad_tool} rejection for {agent_name}, got: {errors}",
                    )

    def test_non_code_reviewer_with_run_command_and_retro_with_search_web_rejected(self) -> None:
        for agent_name in ("agy-scout", "agy-doc-reviewer", "agy-retro-reader"):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                _create_valid_plugin(root)
                (root / "agents" / f"{agent_name}.md").write_text(
                    _agent_md(agent_name, "[read_file, run_command]"),
                    encoding="utf-8",
                )
                errors = validate_plugin.validate_repo(root, skip_agy=True)
                self.assertTrue(
                    any(agent_name in e and "run_command" in e for e in errors),
                    errors,
                )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "agents" / "agy-retro-reader.md").write_text(
                _agent_md("agy-retro-reader", "[read_file, search_web]"),
                encoding="utf-8",
            )
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(
                any("agy-retro-reader" in e and "search_web" in e for e in errors),
                errors,
            )

    def test_agent_missing_required_frontmatter_or_forbidden_keys_rejected(self) -> None:
        cases = (
            ("missing_desc", _agent_md("agy-scout", "[read_file]", desc='""'), "description"),
            ("unquoted_desc", _agent_md("agy-scout", "[read_file]", desc="unquoted desc"), "double-quoted"),
            ("bad_subagent", _agent_md("agy-scout", "[read_file]", subagent="false"), "subagent: true"),
            ("bad_main_agent", _agent_md("agy-scout", "[read_file]", main_agent="true"), "mainAgent: false"),
            ("empty_tools", _agent_md("agy-scout", "[]"), "non-empty list"),
            ("name_mismatch", _agent_md("wrong-name", "[read_file]"), "does not match"),
            ("forbidden_model", _agent_md("agy-scout", "[read_file]", extra="model: demo\n"), "model"),
            ("forbidden_color", _agent_md("agy-scout", "[read_file]", extra="color: blue\n"), "color"),
        )
        for label, content, needle in cases:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                _create_valid_plugin(root)
                (root / "agents" / "agy-scout.md").write_text(content, encoding="utf-8")
                errors = validate_plugin.validate_repo(root, skip_agy=True)
                self.assertTrue(any(needle in e for e in errors), f"{label}: {errors}")

    def test_root_forbidden_files_rejected(self) -> None:
        for rel in ("hooks.json", "AGENTS.md", ".agents/skills", "rules"):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                _create_valid_plugin(root)
                target = root / rel
                if rel.endswith(".json") or rel.endswith(".md"):
                    target.write_text("{}", encoding="utf-8")
                else:
                    target.mkdir(parents=True)
                errors = validate_plugin.validate_repo(root, skip_agy=True)
                self.assertTrue(any(rel in e for e in errors), f"{rel}: {errors}")

    def test_agents_markdown_rules_enforced_and_frontmatter_lines_exempt_from_para_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            bad_body = (
                "这句话包含旧版风格词。\n"
                "这句话包含不能禁用词。\n"
                "第一行\n第二行\n第三行\n第四行\n第五行\n"
            )
            (root / "agents" / "agy-scout.md").write_text(
                _agent_md("agy-scout", "[read_file, search_web]", body=bad_body),
                encoding="utf-8",
            )
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            joined = "\n".join(errors)
            self.assertIn("style_word", joined)
            self.assertIn("banned_phrase", joined)
            self.assertIn("paragraph exceeds 4 lines", joined)

    def test_validate_plugin_rejects_compact_in_skills_and_agents_but_allows_adr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "docs" / "adr").mkdir(parents=True)
            (root / "docs" / "adr" / "002-demo.md").write_text(
                "# ADR 002\n\n- Context: Replaces `/compact` with fresh session handoff.\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_plugin.validate_repo(root, skip_agy=True), [])

            # /compact in skill SKILL.md -> rejected
            (root / "skills" / "demo-skill" / "SKILL.md").write_text(
                "---\n"
                "name: demo-skill\n"
                'description: "用于演示校验流程并输出结构化摘要，当测试需要最小合法技能包时触发，勿用于业务开发。"\n'
                "---\n\n"
                "# Demo Skill\n\n"
                "执行前先运行 `/compact` 压缩上下文。\n",
                encoding="utf-8",
            )
            errs_skill = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(any("forbidden_compact_command" in e for e in errs_skill), errs_skill)

        # /compact in agent -> rejected
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "agents" / "agy-scout.md").write_text(
                _agent_md("agy-scout", "[read_file, search_web]", body="避免 `/compact` 丢失上下文。\n"),
                encoding="utf-8",
            )
            errs_agent = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(any("forbidden_compact_command" in e for e in errs_agent), errs_agent)

    def test_validate_plugin_rejects_cjk_paren_before_bold_close(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.md"
            bad.write_text("普通正文 **方案（说明）**：会出错\n行内代码 `**示例（说明）**` 放行\n```md\n**代码块（说明）**\n```\n", encoding="utf-8")
            hits = validate_plugin._scan_markdown_rules(bad, "agents/demo.md", check_style=True)
            self.assertEqual(len(hits), 1, hits)
            self.assertIn("cjk_paren_before_bold_close", hits[0])

    def test_prompt_budget_body_and_wrapped_list_item_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            # Agent exceeding 1100 body chars and a wrapped list item exceeding 160 chars
            long_wrapped = "- " + ("a" * 90) + "\n  " + ("b" * 90) + "\n"
            table_padding = "\n".join(f"| k{i} | " + ("v" * 40) + " |" for i in range(25))
            (root / "agents" / "agy-scout.md").write_text(
                _agent_md("agy-scout", "[read_file, search_web]", body=long_wrapped + "\n| a | b |\n| - | - |\n" + table_padding + "\n"),
                encoding="utf-8",
            )
            # Skill reference exceeding 4000 body chars and a list item > 200 chars
            ref_dir = root / "skills" / "demo-skill" / "references"
            ref_dir.mkdir(parents=True)
            (ref_dir / "lens.md").write_text(
                "# Lens\n\n- " + ("c" * 120) + "\n  " + ("d" * 100) + "\n\n```text\n" + ("x" * 4100) + "\n```\n",
                encoding="utf-8",
            )
            (root / "skills" / "demo-skill" / "SKILL.md").write_text(
                "---\n"
                "name: demo-skill\n"
                'description: "用于演示校验流程并输出结构化摘要，当测试需要最小合法技能包时触发，勿用于业务开发。"\n'
                "---\n\n"
                "# Demo Skill\n\n"
                "按需读取 `references/lens.md` 并返回结论。\n",
                encoding="utf-8",
            )
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            joined = "\n".join(errors)
            self.assertIn("agents/agy-scout.md: body_budget_exceeded", joined)
            self.assertIn("agents/agy-scout.md:", joined)
            self.assertIn("list_item_budget_exceeded", joined)
            self.assertIn("skills/demo-skill/references/lens.md: body_budget_exceeded", joined)
            budgets = validate_plugin.compute_prompt_budgets(root)
            self.assertEqual(len(budgets["combined_loads"]), 1)
            self.assertGreater(budgets["combined_loads"][0]["combined_chars"], 4000)

    def test_eval_runner_dry_run_and_list_pass(self) -> None:
        proc_list = _run_py(EVAL_RUNNER_SCRIPT, "--list")
        self.assertEqual(proc_list.returncode, 0, proc_list.stdout + proc_list.stderr)
        self.assertIn("route-swarm-run-eng", proc_list.stdout)
        self.assertIn("route-swarm-run-knowledge", proc_list.stdout)

        proc_dry = _run_py(EVAL_RUNNER_SCRIPT, "--dry-run", "--strict-lenses")
        self.assertEqual(proc_dry.returncode, 0, proc_dry.stdout + proc_dry.stderr)
        data = json.loads(proc_dry.stdout)
        self.assertEqual(data["status"], "PASSED")
        self.assertEqual(data["model_calls"], 0)
        self.assertGreaterEqual(data["total_cases"], 8)
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

        proc_manual = _run_py(EVAL_RUNNER_SCRIPT)
        self.assertEqual(proc_manual.returncode, 2)
        manual_data = json.loads(proc_manual.stdout)
        self.assertTrue(manual_data.get("fix"))

        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        import eval_runner  # noqa: E402
        self.assertTrue(any(c["expect_trigger"] is False for c in eval_runner.EVAL_CASES))
        authoring_case = next(c for c in eval_runner.EVAL_CASES if c["id"] == "route-skill-authoring")
        self.assertEqual(authoring_case["bucket"], "direct_positive")

        with tempfile.TemporaryDirectory() as td:
            empty_root = Path(td)
            proc_fail = _run_py(EVAL_RUNNER_SCRIPT, "--dry-run", "--root", str(empty_root))
            self.assertEqual(proc_fail.returncode, 2)
            fail_data = json.loads(proc_fail.stdout)
            self.assertEqual(fail_data["status"], "FAILED")
            self.assertEqual(fail_data["model_calls"], 0)
            self.assertTrue(fail_data["errors"])
            self.assertTrue(fail_data.get("fix"))
            self.assertEqual(fail_data["passed"], 0)

        with tempfile.TemporaryDirectory() as td:
            partial_root = Path(td)
            (partial_root / "skills" / "grilling").mkdir(parents=True)
            (partial_root / "skills" / "grilling" / "SKILL.md").write_text("# grilling\n", encoding="utf-8")
            (partial_root / "agents").mkdir()
            (partial_root / "agents" / "agy-scout.md").write_text("# agy-scout\n", encoding="utf-8")
            proc_partial = _run_py(EVAL_RUNNER_SCRIPT, "--dry-run", "--root", str(partial_root))
            self.assertEqual(proc_partial.returncode, 2)
            partial_data = json.loads(proc_partial.stdout)
            self.assertEqual(partial_data["status"], "FAILED")
            self.assertGreater(partial_data["passed"], 0)
            self.assertLess(partial_data["passed"], partial_data["total_cases"])
            self.assertTrue(partial_data.get("fix"))

    def test_eval_runner_strict_lenses_flags_uncovered_reference(self) -> None:
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        import eval_runner  # noqa: E402

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "skills" / "grilling" / "references").mkdir(parents=True)
            (root / "skills" / "grilling" / "SKILL.md").write_text("# grilling\n", encoding="utf-8")
            (root / "skills" / "grilling" / "references" / "engineering-lenses.md").write_text("# lens\n", encoding="utf-8")
            (root / "skills" / "grilling" / "references" / "new-uncovered-lens.md").write_text("# new\n", encoding="utf-8")
            (root / "agents").mkdir()
            (root / "agents" / "agy-scout.md").write_text("# agy-scout\n", encoding="utf-8")

            cases = [c for c in eval_runner.EVAL_CASES if c["id"] == "route-grill-eng"]
            errs, _ = eval_runner.validate_cases(root, cases, strict_lenses=True)
            self.assertTrue(any("new-uncovered-lens.md" in e for e in errs), errs)

            errs_non_strict, _ = eval_runner.validate_cases(root, cases, strict_lenses=False)
            self.assertEqual(errs_non_strict, [])

    def test_readme_missing_agent_and_lint_skill_mismatch_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "README.md").write_text("# demo-plugin\n\nIncludes `demo-skill`.\n", encoding="utf-8")
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(any("README.md missing agent entry 'agy-scout'" in e for e in errors), errors)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "scripts").mkdir()
            (root / "skills" / "skill-authoring" / "scripts").mkdir(parents=True)
            (root / "scripts" / "lint_skill.py").write_text("# v1\n", encoding="utf-8")
            (root / "skills" / "skill-authoring" / "scripts" / "lint_skill.py").write_text("# v2\n", encoding="utf-8")
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(any("byte-identical" in e for e in errors), errors)

    def test_lint_skill_copies_byte_identical(self) -> None:
        root_lint = (REPO_ROOT / "scripts" / "lint_skill.py").read_bytes()
        skill_lint = (REPO_ROOT / "skills" / "skill-authoring" / "scripts" / "lint_skill.py").read_bytes()
        self.assertEqual(root_lint, skill_lint)

    def test_question_craft_copies_byte_identical(self) -> None:
        grilling_qc = (REPO_ROOT / "skills" / "grilling" / "references" / "question-craft.md").read_bytes()
        spec_grill_qc = (REPO_ROOT / "skills" / "spec-grill" / "references" / "question-craft.md").read_bytes()
        self.assertEqual(grilling_qc, spec_grill_qc)

    def test_question_craft_mismatch_and_single_copy_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "skills" / "grilling" / "references").mkdir(parents=True)
            (root / "skills" / "spec-grill" / "references").mkdir(parents=True)
            (root / "skills" / "grilling" / "references" / "question-craft.md").write_text("# v1\n", encoding="utf-8")
            (root / "skills" / "spec-grill" / "references" / "question-craft.md").write_text("# v2\n", encoding="utf-8")
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(
                any("question-craft.md" in e and "byte-identical" in e for e in errors),
                errors,
            )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_valid_plugin(root)
            (root / "skills" / "grilling" / "references").mkdir(parents=True)
            (root / "skills" / "grilling" / "references" / "question-craft.md").write_text("# only one\n", encoding="utf-8")
            errors = validate_plugin.validate_repo(root, skip_agy=True)
            self.assertTrue(
                any("missing skills/grilling/references/question-craft.md" in e for e in errors),
                errors,
            )

    def test_lint_skill_rejects_root_abs_path_and_dead_reference_links(self) -> None:
        import lint_skill as lint_mod  # noqa: E402

        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "demo-skill"
            (sdir / "references").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\n"
                "name: demo-skill\n"
                'description: "Audits sample files. Use when auditing demo inputs. Do not use for production deploys."\n'
                "---\n\n"
                "# Demo Skill\n\n"
                "Read `references/guide.md` when needed. Bad path: /root/secret/project.\n",
                encoding="utf-8",
            )
            (sdir / "references" / "guide.md").write_text(
                "# Guide\n\n"
                "See `references/missing.md`, [bare](missing.md), [bad](../assets/nope.md), "
                "[double](references/missing2.md), [escape](../../outside.md), and /root/another/path.\n",
                encoding="utf-8",
            )
            errors, _ = lint_mod.lint_skill(sdir)
            joined = "\n".join(errors)
            self.assertIn("/root/secret/project", joined)
            self.assertIn("/root/another/path", joined)
            self.assertIn("references/missing.md", joined)
            self.assertIn("missing.md", joined)
            self.assertIn("../assets/nope.md", joined)
            self.assertIn("../../outside.md", joined)
            self.assertIn("escapes skill directory", joined)
            # Markdown link target should not be double-reported by REF_INTERNAL_RE.
            self.assertEqual(sum(1 for e in errors if "references/missing2.md" in e), 1, errors)

        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "clean-skill"
            (sdir / "references").mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\n"
                "name: clean-skill\n"
                'description: "Audits sample files. Use when auditing demo inputs. Do not use for production deploys."\n'
                "---\n\n"
                "# Clean Skill\n\n"
                "Read `references/a.md` and `references/b.md` when needed.\n"
                "Valid URL https://example.com/root/docs and relative path src/root/index.ts stay clean.\n",
                encoding="utf-8",
            )
            (sdir / "references" / "a.md").write_text(
                "# A\n\n"
                "Cross link to `references/b.md`, [B](./b.md), [B2](b.md), "
                "[Phone](tel:+123456), [FTP](ftp://example.com/a), "
                "https://docs.example.com/references/api.md, other-skill/references/foo.md, "
                "and inline syntax example `[label](path/to/file.md)`.\n\n"
                "```python\n"
                "result = handlers[event_type](payload)\n"
                "```\n",
                encoding="utf-8",
            )
            (sdir / "references" / "b.md").write_text("# B\n\nClean content.\n", encoding="utf-8")
            errors, warnings = lint_mod.lint_skill(sdir)
            self.assertEqual(errors, [])
            self.assertEqual(warnings, [])

    def test_repo_agents_valid_and_least_privilege(self) -> None:
        agent_files, errors = validate_plugin._validate_agents(REPO_ROOT)
        self.assertEqual(errors, [])
        self.assertEqual({p.stem for p in agent_files}, EXPECTED_AGENTS)
        for path in agent_files:
            md_hits = validate_plugin._scan_markdown_rules(path, f"agents/{path.name}", check_style=True)
            self.assertEqual(md_hits, [], f"Style violations in {path.name}: {md_hits}")


class RepoContractTests(unittest.TestCase):
    def test_validate_plugin_skip_agy_passes(self) -> None:
        proc = _run_py(VALIDATE_SCRIPT, "--root", str(REPO_ROOT), "--skip-agy")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_nine_skills_four_agents_and_zero_migrated_skill_refs(self) -> None:
        removed_skill = "swarm-" + "migrate"
        skill_names = {p.name for p in (REPO_ROOT / "skills").iterdir() if p.is_dir()}
        self.assertEqual(skill_names, EXPECTED_SKILLS)
        self.assertFalse((REPO_ROOT / "skills" / removed_skill).exists())

        agent_names = {p.stem for p in (REPO_ROOT / "agents").iterdir() if p.is_file() and p.suffix == ".md"}
        self.assertEqual(agent_names, EXPECTED_AGENTS)

        for forbidden in ("hooks.json", "AGENTS.md", ".agents/skills", "rules"):
            self.assertFalse((REPO_ROOT / forbidden).exists(), f"forbidden root path exists: {forbidden}")

        for path in REPO_ROOT.rglob("*"):
            rel_parts = path.relative_to(REPO_ROOT).parts
            if not path.is_file() or ".git" in rel_parts or "__pycache__" in rel_parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn(removed_skill, text, f"stale reference in {path}")

    def test_dual_mode_lenses_dynamic_workflow_and_agent_contracts(self) -> None:
        grilling_skill = (REPO_ROOT / "skills" / "grilling" / "SKILL.md").read_text(encoding="utf-8")
        grilling_qc = REPO_ROOT / "skills" / "grilling" / "references" / "question-craft.md"
        spec_grill_skill = (REPO_ROOT / "skills" / "spec-grill" / "SKILL.md").read_text(encoding="utf-8")
        spec_grill_tpl = REPO_ROOT / "skills" / "spec-grill" / "assets" / "spec-template.md"
        spec_grill_qc = REPO_ROOT / "skills" / "spec-grill" / "references" / "question-craft.md"
        to_spec_skill = (REPO_ROOT / "skills" / "to-spec" / "SKILL.md").read_text(encoding="utf-8")
        eng_probe = REPO_ROOT / "skills" / "to-spec" / "references" / "engineering-probe.md"
        swarm_run_skill = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        eng_run = REPO_ROOT / "skills" / "swarm-run" / "references" / "engineering-run.md"
        knowledge_wf = REPO_ROOT / "skills" / "swarm-run" / "references" / "knowledge-workflow.md"
        swarm_collab = REPO_ROOT / "skills" / "swarm-run" / "references" / "swarm-collaboration.md"
        fault_list = REPO_ROOT / "skills" / "swarm-run" / "references" / "fault-checklist.md"
        retro_skill = (REPO_ROOT / "skills" / "swarm-retro" / "SKILL.md").read_text(encoding="utf-8")
        retro_grilling_audit = REPO_ROOT / "skills" / "swarm-retro" / "references" / "grilling-audit.md"
        retro_reader = (REPO_ROOT / "agents" / "agy-retro-reader.md").read_text(encoding="utf-8")
        eval_proto = (REPO_ROOT / "skills" / "skill-authoring" / "references" / "eval-protocol.md").read_text(encoding="utf-8")

        for path in (grilling_qc, spec_grill_tpl, spec_grill_qc, eng_probe, eng_run, knowledge_wf, swarm_collab, fault_list, retro_grilling_audit):
            self.assertTrue(path.is_file(), f"missing reference: {path}")

        self.assertIn("references/question-craft.md", grilling_skill)
        self.assertIn("assets/spec-template.md", spec_grill_skill)
        self.assertIn("references/question-craft.md", spec_grill_skill)
        self.assertIn("ask_question", spec_grill_skill)
        self.assertIn("with_budget", spec_grill_skill)
        self.assertIn("保骨架原地扩写", spec_grill_skill)
        self.assertIn("## Agent 执行契约", spec_grill_skill)
        self.assertIn("TODO:", spec_grill_skill)
        self.assertIn("1. 2. 3.", spec_grill_skill)
        for retired in ("本轮改动速览", "待你拍板", "上活下稳", "工程契约附录"):
            self.assertNotIn(retired, spec_grill_skill, f"retired co-editing term {retired!r} in spec-grill/SKILL.md")
        self.assertIn("短词短句分要点", spec_grill_skill)
        self.assertIn("封板前主动查漏补缺", spec_grill_skill)
        self.assertIn("跳过 `ask_question`", spec_grill_skill)
        self.assertIn("标题上下不空行", spec_grill_skill)
        self.assertIn("半角", spec_grill_skill)
        self.assertIn("`「」`", spec_grill_skill)
        spec_grill_tpl_text = spec_grill_tpl.read_text(encoding="utf-8")
        spec_grill_tpl_lines = spec_grill_tpl_text.splitlines()
        self.assertEqual(len(spec_grill_tpl_lines), 16)
        self.assertLessEqual(len(spec_grill_tpl_lines), 20)
        for section in (
            "## 背景与痛点",
            "## 期望行为与场景",
            "## 约束与已知坑 (选填)",
            "## 验收标准 (选填)",
            "## 明确不做 (选填)",
            "## 参考资料",
        ):
            self.assertIn(section, spec_grill_tpl_text)
        self.assertNotIn("- [", spec_grill_tpl_text)
        for fullwidth in ("，", "。", "：", "；", "（", "）", "？", "！", "、", "「", "」", "·", "—", "“", "”", "‘", "’", "【", "】"):
            self.assertNotIn(fullwidth, spec_grill_tpl_text, f"fullwidth punctuation {fullwidth!r} in spec-template.md")
        for idx, line in enumerate(spec_grill_tpl_lines):
            if line.startswith("#"):
                if idx > 0:
                    self.assertTrue(spec_grill_tpl_lines[idx - 1].strip(), f"blank line above heading at line {idx + 1}")
                if idx + 1 < len(spec_grill_tpl_lines):
                    self.assertTrue(spec_grill_tpl_lines[idx + 1].strip(), f"blank line below heading at line {idx + 1}")
        self.assertIn("/agy-dev:spec-grill", swarm_run_skill)
        self.assertIn("unresolved_todos", swarm_run_skill)
        self.assertIn("unresolved_todos", (REPO_ROOT / "skills" / "swarm-ship" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("references/engineering-probe.md", to_spec_skill)
        self.assertIn("references/engineering-run.md", swarm_run_skill)
        self.assertIn("references/knowledge-workflow.md", swarm_run_skill)
        self.assertIn("references/swarm-collaboration.md", swarm_run_skill)
        self.assertIn("references/fault-checklist.md", swarm_run_skill)
        self.assertIn("references/grilling-audit.md", retro_skill)
        self.assertIn("Grilling 有效性审计", retro_reader)

        eng_run_text = eng_run.read_text(encoding="utf-8")
        self.assertIn("unresolved_todos", eng_run_text)
        knowledge_text = knowledge_wf.read_text(encoding="utf-8")
        for name, text in (
            ("engineering-run.md", eng_run_text),
            ("knowledge-workflow.md", knowledge_text),
            ("swarm-retro/SKILL.md", retro_skill),
        ):
            self.assertIn("run_workflow", text, f"missing run_workflow in {name}")
            self.assertIn("with_budget", text, f"missing with_budget in {name}")

        self.assertIn("agy-scout", eng_run_text)
        self.assertIn("agy-code-reviewer", eng_run_text)
        self.assertIn("agy-scout", knowledge_text)
        self.assertIn("agy-doc-reviewer", knowledge_text)
        self.assertIn("agy-retro-reader", retro_skill)
        self.assertIn("scripts/resolve_spec.py", swarm_run_skill)
        self.assertIn("scripts/digest_transcript.py", retro_skill)
        self.assertIn("scripts/spec_cli.py", spec_grill_skill)
        self.assertIn("scripts/spec_cli.py", to_spec_skill)
        debug_fix_skill = (REPO_ROOT / "skills" / "debug-fix" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("scripts/spec_cli.py", debug_fix_skill)
        self.assertTrue((REPO_ROOT / "scripts" / "spec_hub.py").is_file())
        self.assertTrue((REPO_ROOT / "docs" / "adr" / "007-persistent-spec-hub-dev-loop.md").is_file())
        self.assertIn("eval_runner.py", eval_proto)

        adr_files = sorted((REPO_ROOT / "docs" / "adr").glob("*.md"))
        self.assertGreaterEqual(len(adr_files), 1)
        for adr_path in adr_files:
            line_count = len(adr_path.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(line_count, 15, f"{adr_path.name} has {line_count} lines (limit 15)")

    def test_workflow_guardrails_avoid_max_tokens_and_set_review_limits(self):
        skill_md_files = sorted((REPO_ROOT / "skills").rglob("*.md"))
        for md_path in skill_md_files:
            text = md_path.read_text(encoding="utf-8")
            rel = md_path.relative_to(REPO_ROOT).as_posix()
            self.assertNotIn(
                "max_tokens=",
                text,
                f"with_budget in {rel} must not hardcode max_tokens= (cache_read_tokens inflates total_tokens)",
            )

        eng_run = (REPO_ROOT / "skills" / "swarm-run" / "references" / "engineering-run.md").read_text(
            encoding="utf-8"
        )
        knowledge_wf = (REPO_ROOT / "skills" / "swarm-run" / "references" / "knowledge-workflow.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("with_budget(review, max_agents=3, max_seconds=3600)", eng_run)
        self.assertIn("with_budget(audit_doc, max_agents=3, max_seconds=3600)", knowledge_wf)


if __name__ == "__main__":
    unittest.main()
