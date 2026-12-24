#!/usr/bin/env python3
"""Unit tests for skills/create-verification/scripts/verify_sop.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VERIFY_SOP_SCRIPT = REPO_ROOT / "skills" / "create-verification" / "scripts" / "verify_sop.py"


def _run_py(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class VerifySopTests(unittest.TestCase):
    def _init_git(self, repo: Path) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@users.noreply.github.com"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)

    def _commit_all(self, repo: Path, msg: str) -> None:
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=str(repo), check=True, capture_output=True)

    def test_probe_create_mode_detects_surfaces_norms_and_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "package.json").write_text(
                json.dumps({
                    "name": "demo-web",
                    "dependencies": {"react": "^19.0.0"},
                    "scripts": {"dev": "vite", "build": "vite build", "test": "vitest run"},
                }),
                encoding="utf-8",
            )
            (repo / "DESIGN.md").write_text("# Design\n", encoding="utf-8")
            self._commit_all(repo, "init")

            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "READY")
            self.assertEqual(data["mode"], "create")
            self.assertIn("web", data["surfaces"])
            self.assertIn("DESIGN.md", data["existing_norms"])
            cmd_names = {item["name"] for item in data["candidate_commands"]}
            self.assertTrue({"dev", "build", "test"}.issubset(cmd_names))
            self.assertFalse(data["git"]["dirty"])
            self.assertFalse(data["git"]["suspected_external"])

    def test_probe_refresh_mode_dirty_and_external_remote(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "VERIFICATION.md").write_text("# V\n\n## 1. 启动与环境准备\n", encoding="utf-8")
            self._commit_all(repo, "init")
            subprocess.run(
                ["git", "remote", "add", "upstream", "https://example.com/upstream/repo.git"],
                cwd=str(repo),
                check=True,
                capture_output=True,
            )
            (repo / "wip.txt").write_text("dirty\n", encoding="utf-8")
            exclude_file = repo / ".git" / "info" / "exclude"
            exclude_file.write_text("VERIFICATION.md\n", encoding="utf-8")

            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["mode"], "refresh")
            self.assertTrue(data["git"]["dirty"])
            self.assertTrue(data["git"]["suspected_external"])
            self.assertTrue(data["verification_doc"]["exists"])
            self.assertTrue(data["verification_doc"]["excluded_in_git_info"])
            self.assertEqual(data["verification_doc"]["headings"], ["1. 启动与环境准备"])

    def test_probe_invalid_directory_exits_two(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(missing))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "INVALID_CWD")
            self.assertTrue(data.get("fix"))

    def test_check_passes_valid_verification_doc(self) -> None:
        valid_doc = (
            "# VERIFICATION.md\n\n"
            "## 1. 启动与环境准备\n- Python 3.12\n\n"
            "## 2. 快速机械门禁\n- `python -m unittest`\n\n"
            "## 3. 核心业务冒烟与交互路径\n- 运行 CLI 主入口确认返回 0。\n\n"
            "## 4. 项目专属高风险不变量\n- 重复提交订单不得扣减两次库存。\n\n"
            "## 5. 明确豁免项\n- 第三方支付回调仅做人工抽检。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASSED")
            self.assertEqual(data["issues"], [])

    def test_check_blocks_missing_sections_placeholders_secrets_and_bom(self) -> None:
        leaked = "ghp" + "_1234567890abcdef"
        fake_home = "/Users" + "/alice/project"
        bad_doc = (
            "# VERIFICATION.md\n\n"
            "## 1. 启动与环境准备\n"
            "- TODO fill startup command\n"
            f"- token={leaked}\n"
            f"- local={fake_home}\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_bytes(b"\xef\xbb\xbf" + bad_doc.encode("utf-8"))
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "FAILED")
            codes = {item["code"] for item in data["issues"]}
            self.assertIn("UTF8_BOM", codes)
            self.assertIn("MISSING_SECTION", codes)
            self.assertIn("PLACEHOLDER_REMAINING", codes)
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)
            for item in data["issues"]:
                self.assertTrue(item.get("fix"))

    def test_check_passes_minimal_three_core_sections(self) -> None:
        minimal_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n\n"
            "```bash\n"
            "python3 -m unittest discover -s tests -v\n"
            "```\n\n"
            "## 核心业务冒烟与交互路径\n"
            "- 运行 `python3 cli.py --help` 确认返回 0。\n\n"
            "## 项目专属高风险不变量\n"
            "- 幂等重试不得重复扣款。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(minimal_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASSED")
            self.assertEqual(data["issues"], [])

    def test_check_blocks_empty_or_comment_only_gate_code_block(self) -> None:
        base_tail = (
            "\n## 核心业务冒烟与交互路径\n- 执行冒烟命令。\n\n"
            "## 项目专属高风险不变量\n- 状态不可回退。\n"
        )
        cases = [
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n```\n" + base_tail,
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n# run tests here\n// second comment\n```\n" + base_tail,
        ]
        for content in cases:
            with tempfile.TemporaryDirectory() as td:
                doc = Path(td) / "VERIFICATION.md"
                doc.write_text(content, encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
                self.assertEqual(proc.returncode, 2, proc.stdout)
                data = json.loads(proc.stdout)
                codes = {item["code"] for item in data["issues"]}
                self.assertIn("EMPTY_GATE_CODE_BLOCK", codes)
                for item in data["issues"]:
                    self.assertTrue(item.get("fix"))

        valid_with_comment = (
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n# local tests\npython3 -m unittest\n```\n"
            + base_tail
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_with_comment, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_check_blocks_root_local_path(self) -> None:
        fake_root = "/root" + "/workspace/secret-project"
        bad_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n- `python3 -m unittest`\n\n"
            f"## 核心业务冒烟与交互路径\n- 位于 `{fake_root}`。\n\n"
            "## 项目专属高风险不变量\n- 保持脱敏。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(bad_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            codes = {item["code"] for item in data["issues"]}
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)

    def test_check_exempts_angle_cli_args_in_code_but_blocks_real_placeholders(self) -> None:
        valid_cli_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n\n"
            "```bash\n"
            "python3 scripts/verify_sop.py check --file <path>\n"
            "python3 tool.py <command>\n"
            "```\n\n"
            "## 核心业务冒烟与交互路径\n"
            "- 运行 `python3 scripts/verify_sop.py check --file <path>` 或 ``cli <command>`` 核对用法。\n\n"
            "## 项目专属高风险不变量\n"
            "- CLI 参数解析不得静默吞错。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_cli_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        prose_angle_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n- `python3 -m unittest`\n\n"
            "## 核心业务冒烟与交互路径\n- 打开 <path> 并执行 <command>。\n\n"
            "## 项目专属高风险不变量\n- 无异常。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(prose_angle_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            codes = {item["code"] for item in json.loads(proc.stdout)["issues"]}
            self.assertIn("PLACEHOLDER_REMAINING", codes)

        for real_placeholder in ("TODO", "待补充", "替换为本仓库", "<填写路径>", "{{cmd}}"):
            bad_code_doc = (
                "# VERIFICATION.md\n\n"
                "## 快速机械门禁\n\n"
                "```bash\n"
                f"echo {real_placeholder}\n"
                "```\n\n"
                "## 核心业务冒烟与交互路径\n- 执行冒烟。\n\n"
                "## 项目专属高风险不变量\n- 保持稳定。\n"
            )
            with tempfile.TemporaryDirectory() as td:
                doc = Path(td) / "VERIFICATION.md"
                doc.write_text(bad_code_doc, encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
                self.assertEqual(proc.returncode, 2, f"Expected failure for {real_placeholder}: {proc.stdout}")
                codes = {item["code"] for item in json.loads(proc.stdout)["issues"]}
                self.assertIn("PLACEHOLDER_REMAINING", codes)

    def test_probe_detects_js_lockfile_package_managers(self) -> None:
        cases = (
            ("pnpm-lock.yaml", "pnpm"),
            ("yarn.lock", "yarn"),
            ("bun.lock", "bun"),
            ("bun.lockb", "bun"),
            (None, "npm"),
        )
        for lockfile, expected_pm in cases:
            with tempfile.TemporaryDirectory() as td:
                repo = Path(td)
                (repo / "package.json").write_text(
                    json.dumps({"name": "demo", "scripts": {"test": "vitest run", "build": "vite build"}}),
                    encoding="utf-8",
                )
                if lockfile:
                    (repo / lockfile).write_text("", encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["tooling"]["js_package_manager"], expected_pm)
                cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
                self.assertEqual(cmds["test"], f"{expected_pm} run test")
                self.assertEqual(cmds["build"], f"{expected_pm} run build")

    def test_probe_detects_python_uv_pytest_ruff_and_interpreters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "pyproject.toml").write_text(
                "[project]\nname = 'demo'\n\n[tool.pytest.ini_options]\ntestpaths = ['tests']\n\n[tool.ruff]\nline-length = 100\n",
                encoding="utf-8",
            )
            (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
            (repo / "tests").mkdir()
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertIn("python", data["surfaces"])
            self.assertTrue(data["tooling"]["uv"])
            self.assertIn(data["tooling"]["preferred_python"], ("python3", "python"))
            self.assertTrue(data["tooling"]["python_interpreters"])
            cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
            self.assertEqual(cmds["pytest"], "uv run pytest")
            self.assertEqual(cmds["ruff"], "uv run ruff check .")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            preferred = data["tooling"]["preferred_python"]
            cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
            self.assertEqual(cmds["pytest"], f"{preferred} -m pytest")

    def test_probe_suspected_external_conservative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
            self._commit_all(repo, "init")
            subprocess.run(
                ["git", "remote", "add", "origin", "https://example.com/me/repo.git"],
                cwd=str(repo),
                check=True,
                capture_output=True,
            )
            proc_self = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc_self.returncode, 0, proc_self.stdout + proc_self.stderr)
            self.assertFalse(json.loads(proc_self.stdout)["git"]["suspected_external"])

            exclude_file = repo / ".git" / "info" / "exclude"
            exclude_file.write_text("VERIFICATION.md\n", encoding="utf-8")
            proc_excl = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc_excl.returncode, 0, proc_excl.stdout + proc_excl.stderr)
            data_excl = json.loads(proc_excl.stdout)
            self.assertTrue(data_excl["git"]["suspected_external"])
            self.assertTrue(data_excl["verification_doc"]["excluded_in_git_info"])


if __name__ == "__main__":
    unittest.main()
