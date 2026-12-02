#!/usr/bin/env python3
"""Smoke tests for ``wk code-map`` and ``wk tests-for``."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

WATCHES = (
    "workflow-source/pyproject.toml",
    "workflow-source/workflow_kit/*",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from workflow_kit.common.code_map import build_code_map, tests_for_files  # noqa: E402
from workflow_kit.workflow_kit_cli import run_workflow_kit_cli as cli_main  # noqa: E402


class TestCodeMapAndTestsFor(unittest.TestCase):
    def test_build_code_map_excludes_heavy_dirs_and_indexes_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
            (root / "src" / "srv.go").write_text("package main\nfunc Serve() {}\n", encoding="utf-8")
            (root / "src" / "ui.js").write_text("export function render() {}\n", encoding="utf-8")
            (root / "dist").mkdir()
            (root / "dist" / "ignored.py").write_text("def should_skip(): pass\n", encoding="utf-8")

            res = build_code_map(root)
            paths = {e["path"] for e in res["files"]}
            self.assertEqual(paths, {"src/app.py", "src/srv.go", "src/ui.js"})

            q_res = build_code_map(root, query="Serve")
            self.assertEqual(q_res["file_count"], 1)
            self.assertEqual(q_res["files"][0]["symbols"][0]["name"], "Serve")

    def test_tests_for_files_matches_watches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests_dir = root / "workflow-source" / "tests"
            tests_dir.mkdir(parents=True)
            (tests_dir / "check_alpha.py").write_text(
                'WATCHES = ("workflow-source/workflow_kit/hub/*",)\n',
                encoding="utf-8",
            )
            (tests_dir / "check_beta.py").write_text(
                'WATCHES = ("docs/*",)\n',
                encoding="utf-8",
            )
            res = tests_for_files(root, ["workflow-source/workflow_kit/hub/ui.py"])
            matched = [c["check"] for c in res["checks"]]
            self.assertEqual(matched, ["check_alpha.py"])

    def test_cli_code_map_and_tests_for(self) -> None:
        import io
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "code_outline.py").write_text("def extract_symbols():\n    return []\n", encoding="utf-8")
            tests_dir = root / "workflow-source" / "tests"
            tests_dir.mkdir(parents=True)
            (tests_dir / "check_code_map.py").write_text(
                'WATCHES = ("src/code_outline.py",)\n',
                encoding="utf-8",
            )

            buf1 = io.StringIO()
            with redirect_stdout(buf1):
                rc1 = cli_main(["code-map", "--repo-root", str(root), "--query", "extract_symbols", "--json"])
            self.assertEqual(rc1, 0)
            data1 = json.loads(buf1.getvalue())
            self.assertTrue(any(f["path"].endswith("code_outline.py") for f in data1["files"]))

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["tests-for", "--repo-root", str(root), "src/code_outline.py", "--json"])
            self.assertEqual(rc2, 0)
            data2 = json.loads(buf2.getvalue())
            checks = {c["check"] for c in data2["checks"]}
            self.assertIn("check_code_map.py", checks)


if __name__ == "__main__":
    unittest.main()
