# -*- coding: utf-8 -*-
"""共享动效规格与系统“减少动态效果”偏好。

动效只服务于反馈、连续、层级或状态解释。所有弹簧都从当前值继续，
不排队、不回到起点，因此快速连点或中途反向时能够自然接续。
"""
from __future__ import annotations

import ctypes
import os
import time

from PySide6 import QtCore


class Motion:
    """统一动效 token。

    弹簧参数为 (stiffness, damping_ratio, epsilon)。界面控件优先使用这些
    预设；灵动岛本体保留其既有的液态物理参数，以免改变产品标志性的手感。
    """

    # Qt 原生补间时长（毫秒）。退出比入场短，避免妨碍下一步操作。
    MICRO_MS = 90
    CONTROL_MS = 160
    PANEL_ENTER_MS = 200
    PANEL_EXIT_MS = 140
    # 主动画驱动间隔：约 120Hz 目标，空闲态仍由各控件降低频率。
    FRAME_MS = 8

    HOVER_SPRING = (420.0, 1.0, 0.01)
    PRESS_SPRING = (600.0, 0.7, 0.01)
    TOGGLE_SPRING = (520.0, 0.82, 0.002)
    SEGMENT_SPRING = (520.0, 0.72, 0.002)
    PROGRESS_SPRING = (520.0, 1.0, 0.002)
    NAV_SPRING = (520.0, 0.82, 0.002)
    # 灵动岛主转场只存 (stiffness, damping_ratio)：继续保持液态手感，
    # 展开约 290ms 首达、收起约 300ms 首达，内容再接力淡入。
    ISLAND_ENTER_SPRING = (240.0, 0.82)
    ISLAND_EXIT_SPRING = (320.0, 0.85)
    # 桌面卡片：从贴边细条长成/收回收纳卡片，比灵动岛略快，仍保留轻微回弹。
    CARD_ENTER_SPRING = (420.0, 0.84)
    CARD_EXIT_SPRING = (520.0, 0.90)
    # 桌面小岛松手后的边缘吸附：法向低阻尼撞边回弹，沿边方向轻一些。
    CARD_SNAP_GAP_SPRING = (300.0, 0.38)
    CARD_SNAP_ALONG_SPRING = (240.0, 0.74)
    # 桌面小岛从横向胶囊翻成竖向胶囊时的弹簧。
    CARD_ORIENT_SPRING = (300.0, 0.72)
    # 桌面小岛在“4 像素细边”和正常胶囊之间伸缩；拖动时就是靠它长回胶囊。
    CARD_STRIP_SPRING = (460.0, 0.84)
    # 底部 Dock：滑出/收回与图标悬停放大。
    DOCK_REVEAL_SPRING = (430.0, 0.82)
    DOCK_MAG_SPRING = (420.0, 0.76)

    ENTER_EASING = QtCore.QEasingCurve.Type.OutCubic
    EXIT_EASING = QtCore.QEasingCurve.Type.InCubic


_REDUCED_ENV = "TIDISLE_REDUCED_MOTION"
_windows_cache: tuple[float, bool] | None = None


def _query_windows_reduced_motion() -> bool:
    """读取 Windows「设置 → 辅助功能 → 视觉效果 → 动画效果」。"""
    if os.name != "nt":
        return False
    try:
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        if ok:
            return not bool(enabled.value)
    except Exception:  # noqa: BLE001 - 拿不到系统设置时按“开启动画”处理
        pass
    return False


def reduced_motion() -> bool:
    """是否应减少动态效果。

    默认跟随 Windows 系统开关（最多缓存 2 秒，不用重启应用）；
    设置环境变量 ``TIDISLE_REDUCED_MOTION=1/0`` 可覆盖，便于手动验证。
    """
    override = os.environ.get(_REDUCED_ENV)
    if override is not None and override.strip() != "":
        return override.strip().lower() in ("1", "true", "yes", "on")
    global _windows_cache
    now = time.monotonic()
    if _windows_cache is None or now - _windows_cache[0] >= 2.0:
        _windows_cache = (now, _query_windows_reduced_motion())
    return _windows_cache[1]


def play_window_entrance(window: QtCore.QObject, attribute: str = "_entrance_anim"):
    """弹窗只做透明度入场：淡入 200ms，OutCubic；减少动态效果时立即显示。

    不改窗口几何，避免拖动式入场不断重采样毛玻璃背景；关闭仍保持即时。
    """
    existing = getattr(window, attribute, None)
    if existing is not None:
        try:
            existing.stop()
        except RuntimeError:
            pass
    setter = getattr(window, "setWindowOpacity", None)
    if reduced_motion() or setter is None:
        if setter is not None:
            setter(1.0)
        return None
    animation = QtCore.QPropertyAnimation(window, b"windowOpacity", window)
    animation.setDuration(Motion.PANEL_ENTER_MS)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(Motion.ENTER_EASING)
    setattr(window, attribute, animation)
    animation.start()
    return animation
