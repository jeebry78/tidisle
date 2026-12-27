#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从根目录 CHANGELOG.md 提取当前版本的更新说明，供 GitHub Actions 发布使用。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tidisle.core.changelog import find_changelog, load_changelog  # noqa: E402
from tidisle.version import __version__  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="Git 标签，例如 v1.4.0")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    tag_version = args.tag.strip().lstrip("v")
    if tag_version != __version__:
        parser.error(f"标签 {args.tag} 与 tidisle/version.py 的版本 {__version__} 不一致")
    section = find_changelog(load_changelog(ROOT / "CHANGELOG.md"), __version__)
    if section is None:
        parser.error(f"CHANGELOG.md 中没有 v{__version__} 的更新日志")
    if not section["changes"]:
        parser.error(f"CHANGELOG.md 中 v{__version__} 没有更新内容")

    lines = [f"## v{section['version']}" + (f" · {section['date']}" if section["date"] else "")]
    lines.append("")
    lines.extend(f"- {change}" for change in section["changes"])
    args.output.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote release notes for v{__version__}: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
