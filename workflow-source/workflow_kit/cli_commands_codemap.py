"""workflow_kit.cli_commands_codemap - code-map and tests-for CLI subcommands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from workflow_kit.cli_registry import register
from workflow_kit.common.code_map import build_code_map, tests_for_files
from workflow_kit.common.glossary import query_glossary, verify_glossary

__all__ = ["cmd_code_map", "cmd_glossary", "cmd_tests_for"]


@register("code-map")
def cmd_code_map(argv: list[str]) -> int:
    """Build or query the repository symbol/line code map."""
    parser = argparse.ArgumentParser(prog="wk code-map")
    parser.add_argument("--repo-root", default=".", help="Repository root path.")
    parser.add_argument("--query", default=None, help="Filter files/symbols by case-insensitive substring.")
    parser.add_argument("--include-docs", action="store_true", help="Include Markdown heading outlines.")
    parser.add_argument("--output", default=None, help="Optional file path to write the JSON output.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2

    repo_root = Path(args.repo_root).resolve()
    result = build_code_map(repo_root, query=args.query, include_docs=args.include_docs)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")

    if args.json:
        print(rendered)
    else:
        print(f"code-map: {result['file_count']} file(s)")
        for entry in result["files"]:
            syms = ", ".join(f"{s['name']}({s['lines']})" for s in entry["symbols"][:8])
            more = f" +{len(entry['symbols']) - 8}" if len(entry["symbols"]) > 8 else ""
            print(f"  {entry['path']} ({entry['lines']}L): {syms}{more}")
    return 0


@register("tests-for")
def cmd_tests_for(argv: list[str]) -> int:
    """Find check_*.py scripts whose WATCHES match the given file paths."""
    parser = argparse.ArgumentParser(prog="wk tests-for")
    parser.add_argument("files", nargs="+", help="Changed or target file paths.")
    parser.add_argument("--repo-root", default=".", help="Repository root path.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2

    repo_root = Path(args.repo_root).resolve()
    result = tests_for_files(repo_root, list(args.files))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"tests-for ({len(result['checks'])} matched):")
        for item in result["checks"]:
            print(f"  {item['check']}  <- {', '.join(item['matched_files'])}")
        if result["watches_all_checks"]:
            print(f"  (watches_all: {len(result['watches_all_checks'])} checks)")
    return 0


@register("glossary")
def cmd_glossary(argv: list[str]) -> int:
    """Query docs/GLOSSARY.md or verify its doc/source/test links."""
    parser = argparse.ArgumentParser(prog="wk glossary")
    parser.add_argument("--repo-root", default=".", help="Repository root path.")
    parser.add_argument("--query", default=None, help="Filter entries by term, alias, or definition.")
    parser.add_argument("--verify", action="store_true", help="Verify all referenced doc/source/test paths exist.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2

    repo_root = Path(args.repo_root).resolve()
    if args.verify:
        res = verify_glossary(repo_root)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif res["ok"]:
            print(f"glossary: OK ({res['entry_count']} entries, {res['checked_paths']} paths)")
        else:
            print(f"glossary: FAIL ({len(res['missing'])} missing)")
            for item in res["missing"]:
                print(f"  [{item['term']}] {item['category']}: {item['path']}")
        return 0 if res["ok"] else 1

    res = query_glossary(repo_root, query=args.query)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"glossary ({res['count']} matched):")
        for entry in res["entries"]:
            print(f"  [{entry['term']}] {entry['definition']}")
            if entry["docs"]:
                print(f"    문서: {', '.join(entry['docs'])}")
            if entry["sources"]:
                print(f"    소스: {', '.join(entry['sources'])}")
            if entry["tests"]:
                print(f"    검증: {', '.join(entry['tests'])}")
    return 0
