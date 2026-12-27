# -*- coding: utf-8 -*-
"""Tidisle 品牌资源：托盘、窗口、设置页与安装包共用一套图标。"""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtGui

ASSETS = Path(__file__).resolve().parents[1] / "assets"
ICON_ICO = ASSETS / "tidisle.ico"
ICON_PNG = ASSETS / "tidisle-256.png"

_ICON: QtGui.QIcon | None = None


def app_icon() -> QtGui.QIcon:
    """返回 Tidisle 图标；资源缺失时返回空图标，不阻断启动。"""
    global _ICON
    if _ICON is None:
        _ICON = QtGui.QIcon()
        for path in (ICON_ICO, ICON_PNG):
            if not path.is_file():
                continue
            icon = QtGui.QIcon(str(path))
            if not icon.isNull():
                _ICON = icon
                break
    return _ICON
