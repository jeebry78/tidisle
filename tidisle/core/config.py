# -*- coding: utf-8 -*-
"""配置：项目根目录下的 config.json，缺省值见 DEFAULTS。点号路径读写：cfg.get("weather.city")。"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

from PySide6 import QtCore

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.json"
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)


def _default_edge_path() -> str:
    candidates = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return os.path.normpath(candidate).replace("\\", "/")
    return "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"


def default_launcher_items() -> list[dict]:
    return [
        {"name": "回收站", "path": "shell:RecycleBinFolder", "icon": "builtin:recycle_bin"},
        {"name": "文件资源管理器", "path": "C:/Windows/explorer.exe"},
        {"name": "Microsoft Edge", "path": _default_edge_path()},
    ]


DEFAULTS: dict = {
    "island": {
        "edge": "top",              # top / bottom / left / right
        "pos": 0.5,                 # 沿边位置 0..1
        "screen": 0,
        "screen_name": "",          # 拖动后记住显示器名称；兼容旧配置的序号
        "hidden_pages": [],         # 隐藏的导航页
        "theme": "auto",            # auto / light / dark
        "hide_fullscreen": False,      # True = 全屏游戏/无边框全屏时隐藏灵动岛；卡片/Dock 固定在桌面底层
        "hover_expand_ms": 120,
        "collapse_delay_ms": 180,
        "exclude_from_capture": False,  # False = 灵动岛出现在截图 / 录屏里（取背景时只临时排除自己）
        "blur_fps": 8,
        "scale": 1.0,
        "default_tab": "home",
        "expand_mode": "hover",     # hover = 悬停展开 / always = 常驻展开 / never = 保持收起
        "pinned": False,            # 旧版"保持展开"（兼容）
        "compact_view": "clock",    # 收起态视图：clock / pet / music（滚轮切换）
        "edge_strip": False,        # 收起时主灵动岛只在屏幕边缘保留 4 像素细条
        "auto_cycle_s": 30,         # 时间天气与小形象自动轮换的间隔（秒），0 = 不轮换
        "passthrough": False,       # 可穿透：鼠标穿过灵动岛，只响应右键（不影响展开 / 收起）
    },
    "desktop_card": {
        "enabled": True,            # 桌面上的收纳小岛与卡片
        "screen": 0,                # 显示器序号（兼容/回退）
        "screen_name": "",          # 拖动后记住的显示器名称
        "edge": "right",            # 吸附边：top / bottom / left / right
        "pos": 0.5,                 # 沿吸附边的位置 0..1
        "hover_expand_ms": 110,     # 鼠标停在小岛上多久后展开
        "collapse_delay_ms": 260,   # 鼠标离开多久后收起
        "edge_strip": False,        # 收起时桌面卡片只在屏幕边缘保留 4 像素细条
    },
    "dock": {
        "enabled": True,            # 桌面底部的液态玻璃快捷 Dock
        "auto_hide": True,          # True = 鼠标靠近屏幕底部才滑出
        "hide_delay_ms": 360,       # 鼠标离开 Dock 多久后收回
        "screen_name": "",          # 留空 = 主显示器
        "default_apps_seeded": False,  # 首次加载时补齐回收站/资源管理器/Edge
    },
    "desktop": {
        "double_click_hide_icons": True,  # 双击桌面空白处切换桌面图标显示
    },
    "hotkeys": {
        "toggle": "Ctrl+Alt+I",
        "translate": "Ctrl+Alt+J",
        "clipboard": "Ctrl+Alt+V",
    },
    "media": {
        "auto_show": True,           # 开始播放时收起态自动切到音乐（暂停 8 秒后切回）
        "lyrics": True,              # 收起态显示歌词（网易云优先，LRCLIB 回退）
        "netease_log": True,         # 读取网易云本地日志获得播放状态与进度（网易云默认不接入系统媒体控件）
        "priority": ["cloudmusic", "bilibili", "chrome", "zen", "msedge", "firefox"],
    },
    "notify": {
        # wpndatabase 中的 NotificationHandler.PrimaryId 前缀 -> 显示名 / 类型
        "toast_apps": {
            "QQ": {"name": "QQ", "kind": "qq"},
            "ThunderbirdToast": {"name": "邮件", "kind": "mail"},
            "Weixin": {"name": "微信", "kind": "wechat"},
        },
        # 任务栏闪烁（FlashWindow）的进程 -> 显示名 / 类型
        "flash_processes": {
            "weixin.exe": {"name": "微信", "kind": "wechat"},
            "wechat.exe": {"name": "微信", "kind": "wechat"},
            "qq.exe": {"name": "QQ", "kind": "qq"},
            "thunderbird.exe": {"name": "邮件", "kind": "mail"},
        },
        "open": {
            "qq": "",          # 例：C:/Program Files/Tencent/QQNT/QQ.exe
            "wechat": "",      # 例：C:/Program Files/Tencent/Weixin/Weixin.exe
            "mail": "",        # 例：C:/Program Files/Mozilla Thunderbird/thunderbird.exe
        },
    },
    "weather": {
        "api_key": "",         # 留空 = 使用 Open-Meteo（免费、无需 Key）；填 OpenWeather Key 则改用 OpenWeather
        "city": "上海",
        "lat": None,
        "lon": None,
        "units": "metric",
        "lang": "zh_cn",
        "interval_min": 15,
        "cities": [],          # [{"name": "上海", "lat": 31.23, "lon": 121.47}]，第一个显示在收起态
    },
    "brightness": {"twinkle": ""},   # 留空 = 直接用 DDC/CI / WMI（便携版 Twinkle 每次调用都会弹"安装中"）
    "clash": {
        "config_dir": "%APPDATA%/io.github.clash-verge-rev.clash-verge-rev",
        "proxy_port": 7897,
        "app": "",                   # clash-verge.exe 路径（「打开 Clash Verge」按钮用）
    },
    "translate": {
        "api_key": "",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "import_from": "",           # 可选：从另一个 JSON 配置的 translate.api_key 读取 Key
    },
    "apps": {
        # 托盘里的应用（窗口被隐藏）：发送应用自己的"显示窗口"热键让它恢复（微信默认 Ctrl+Alt+W）
        "restore_hotkey": {
            "weixin.exe": "Ctrl+Alt+W",
            "wechat.exe": "Ctrl+Alt+W",
        },
    },
    "mail": {
        "interval_s": 120,
        # IMAP 账户（首次运行自动从 Thunderbird 读取服务器和用户名）；填入授权码 / 应用专用密码后才会检查
        "imap": [],
    },
    "live": {
        "models_dir": "models",     # parakeet-ja-0.6b-int8/ 与 silero_vad.onnx 所在目录
        "audio": {"source": "loopback", "device": "", "block_ms": 80},
        "vad": {"threshold": 0.4, "min_silence_ms": 350, "min_speech_ms": 200, "max_segment_s": 10},
        "asr": {"partial": True, "draft_mode": "rolling", "draft_interval_ms": 500, "draft_threads": 4,
                "final_engine": "parakeet", "final_threads": 6, "max_segment_s": 10, "context_prompt": False},
        "translate": {"enabled": True, "live": True, "live_min_interval_ms": 900, "live_min_new_chars": 4,
                      "context_lines": 3},
    },
    "learn": {
        "deck": "日语::生词",          # Anki 牌组
        "ankiconnect_url": "",        # 留空 = 本机 127.0.0.1:8765；AnkiConnect Android 填 手机IP:8765
        "auto_sync": False,           # 加词后 / 每 20 秒自动推送到 Anki（Anki 开着时）
        "screenshot": False,          # 加词时截取播放器画面作为卡片配图
        "player_title": "",           # 播放器窗口标题关键字（截图用），如 "Kazumi"
        "source": "",
    },
    "clipboard": {"max": 10},      # 只保留最近 10 条（置顶的不计）
    "update": {
        "auto_check": True,        # 启动后及每隔一段时间检查 GitHub Releases
        "auto_download": False,    # 发现新版本后在后台下载（默认关闭，安装前仍会提示）
        "check_interval_h": 6,     # 后台检查间隔（小时），0 = 只检查一次
        "accelerate": True,        # 检查或下载 GitHub 更新时自动尝试加速镜像
        "mirrors": [],             # 自定义加速前缀（https://.../）；留空使用内置镜像列表
    },
    "tutorial": {
        "seen": False,             # 完成或关闭过新手教程后不再自动弹出
    },
    "launcher": default_launcher_items(),
}


def _launcher_key(value) -> str:
    text = os.path.expandvars(os.path.expanduser(str(value or ""))).strip()
    if not text:
        return ""
    if text.lower().startswith("shell:"):
        return text.lower()
    return os.path.normcase(os.path.normpath(os.path.abspath(text)))


def merge_default_launcher(existing) -> list[dict]:
    """一次性把三个默认应用按顺序放进固定列表，保留已有自定义项。"""
    defaults = default_launcher_items()
    raw = list(existing) if isinstance(existing, list) else []
    used: set[int] = set()
    result: list[dict] = []
    for default in defaults:
        key = _launcher_key(default["path"])
        found = None
        for index, item in enumerate(raw):
            if index in used or not isinstance(item, dict):
                continue
            if _launcher_key(item.get("path")) == key:
                found = dict(item)
                used.add(index)
                break
        result.append(found if found is not None else dict(default))
    default_keys = {_launcher_key(item["path"]) for item in defaults}
    for index, item in enumerate(raw):
        if index in used or not isinstance(item, dict):
            continue
        if _launcher_key(item.get("path")) in default_keys:
            continue
        result.append(dict(item))
    return result


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(path or "")))


class Config(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self._lock = threading.RLock()
        self.data: dict = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        user = {}
        exists = CONFIG_PATH.exists()
        parsed = False
        if exists:
            try:
                loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                user = loaded if isinstance(loaded, dict) else {}
                parsed = isinstance(loaded, dict)
            except Exception as e:  # noqa: BLE001
                print("config.json 解析失败，使用默认值：", e)
        if isinstance(user, dict):
            # 已移除的功能：清理旧配置里残留的股票设置和无效页面 id。
            user.pop("stocks", None)
            island = user.get("island")
            if isinstance(island, dict):
                hidden = island.get("hidden_pages")
                if isinstance(hidden, list):
                    island["hidden_pages"] = [k for k in hidden if k not in ("stock", "usage")]
                for key in ("last_tab", "default_tab"):
                    if island.get(key) in ("stock", "usage"):
                        island[key] = "home"
        seeded = False
        migrated_edge_strip = False
        if parsed and isinstance(user, dict):
            # 极简细边从共享开关拆成两项：旧配置首次加载时把共享值复制给桌面卡片；
            # 之后两边各自保存，不再相互影响。
            island_cfg = user.get("island")
            if isinstance(island_cfg, dict) and "edge_strip" in island_cfg:
                card_cfg = user.get("desktop_card")
                if not isinstance(card_cfg, dict):
                    card_cfg = {}
                    user["desktop_card"] = card_cfg
                if "edge_strip" not in card_cfg:
                    card_cfg["edge_strip"] = bool(island_cfg.get("edge_strip"))
                    migrated_edge_strip = True
        with self._lock:
            self.data = _merge(DEFAULTS, user)
            dock_cfg = self.data.get("dock")
            if not isinstance(dock_cfg, dict):
                dock_cfg = {}
                self.data["dock"] = dock_cfg
            if not bool(dock_cfg.get("default_apps_seeded", False)):
                self.data["launcher"] = merge_default_launcher(self.data.get("launcher"))
                dock_cfg["default_apps_seeded"] = True
                seeded = True
        if not exists or (parsed and (seeded or migrated_edge_strip)):
            try:
                self.save()
            except OSError:
                pass

    def save(self):
        with self._lock:
            text = json.dumps(self.data, ensure_ascii=False, indent=2)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)

    def get(self, key: str, default=None):
        with self._lock:
            cur = self.data
            for part in key.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return default
                cur = cur[part]
            return cur

    def set(self, key: str, value, save: bool = True):
        with self._lock:
            parts = key.split(".")
            cur = self.data
            for part in parts[:-1]:
                cur = cur.setdefault(part, {})
            cur[parts[-1]] = value
        if save:
            self.save()


cfg = Config()
