#!/usr/bin/env python3
"""Smoke tests for ``docs/GLOSSARY.md`` and ``wk glossary``."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

WATCHES = (
    "docs/GLOSSARY.md",
    "workflow-source/pyproject.toml",
    "workflow-source/workflow_kit/common/glossary.py",
    "workflow-source/workflow_kit/cli_commands_codemap.py",
    "workflow-source/workflow_kit/workflow_kit_cli.py",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from workflow_kit.common.glossary import query_glossary, verify_glossary  # noqa: E402
from workflow_kit.workflow_kit_cli import run_workflow_kit_cli  # noqa: E402


class TestGlossary(unittest.TestCase):
    def test_verify_glossary_all_paths_exist(self) -> None:
        res = verify_glossary(REPO_ROOT)
        self.assertTrue(res["ok"], f"missing paths: {res['missing']}")
        self.assertGreaterEqual(res["entry_count"], 12)
        self.assertGreaterEqual(res["checked_paths"], 30)

    def test_query_glossary_by_alias_and_term(self) -> None:
        res = query_glossary(REPO_ROOT, query="DCR")
        self.assertGreaterEqual(res["count"], 1)
        first = res["entries"][0]
        self.assertIn("결정 변경", first["term"])
        self.assertTrue(first["docs"])
        self.assertTrue(first["sources"])
        self.assertTrue(first["tests"])

    def test_cli_glossary_query_and_verify(self) -> None:
        buf1 = io.StringIO()
        with redirect_stdout(buf1):
            rc1 = run_workflow_kit_cli(["glossary", "--repo-root", str(REPO_ROOT), "--verify", "--json"])
        self.assertEqual(rc1, 0)
        self.assertTrue(json.loads(buf1.getvalue())["ok"])

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_workflow_kit_cli(["glossary", "--repo-root", str(REPO_ROOT), "--query", "콜사인", "--json"])
        self.assertEqual(rc2, 0)
        self.assertGreaterEqual(json.loads(buf2.getvalue())["count"], 1)


if __name__ == "__main__":
    unittest.main()
