# -*- coding: utf-8 -*-
"""解析项目根目录的 CHANGELOG.md，供设置窗口与发布脚本共用（不依赖 Qt）。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG_PATH = ROOT / "CHANGELOG.md"

_SECTION = re.compile(
    r"^##\s+v?(\d+\.\d+\.\d+)\s*(?:[·\-—]\s*(\d{4}-\d{2}-\d{2}))?\s*$",
    re.MULTILINE,
)


def parse_changelog(text: str) -> list[dict]:
    """把 Markdown 更新日志解析成 [{version, date, changes, body}]。"""
    matches = list(_SECTION.finditer(text))
    sections: list[dict] = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[match.end():end].strip()
        changes: list[str] = []
        for line in block.splitlines():
            line = line.strip()
            if line.startswith(("- ", "* ")):
                changes.append(line[2:].strip())
            elif line.startswith("### "):
                changes.append(line[4:].strip())
        sections.append({
            "version": match.group(1),
            "date": match.group(2) or "",
            "changes": changes,
            "body": block,
        })
    return sections


def load_changelog(path: Path = CHANGELOG_PATH) -> list[dict]:
    try:
        return parse_changelog(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return []


def find_changelog(sections: list[dict], version: str) -> dict | None:
    for section in sections:
        if section["version"] == version:
            return section
    return None


def release_changes(info: dict) -> list[str]:
    """从 GitHub Release 的 body 提取更新条目；没有 Markdown 结构时保留原文。"""
    notes = str(info.get("notes") or "").strip()
    if not notes:
        return []
    version = str(info.get("version") or "")
    section = find_changelog(parse_changelog(notes), version)
    if section and section.get("changes"):
        return list(section["changes"])
    bullets = [
        line.strip()[2:].strip()
        for line in notes.splitlines()
        if line.strip().startswith(("- ", "* "))
    ]
    return bullets or [notes]


def plain_changes(changes: list[str]) -> list[str]:
    """设置页展示用：去掉 Markdown 行内代码和加粗标记。"""
    return [str(line).replace("`", "").replace("**", "") for line in changes]
