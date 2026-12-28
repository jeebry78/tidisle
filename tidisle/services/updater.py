# -*- coding: utf-8 -*-
"""GitHub Releases 自动更新：检查版本、下载安装包、校验 SHA-256、重启安装。

更新源固定为 jeebry78/tidisle 的公开 Release。安装流程只在安装版中启用；
源码运行只能检查更新并打开 Releases 页面，避免把安装包覆盖到开发目录。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
from PySide6 import QtCore

from ..core.config import ROOT
from ..version import __version__

UPDATE_OWNER = "jeebry78"
UPDATE_REPO = "tidisle"
REPOSITORY_URL = f"https://github.com/{UPDATE_OWNER}/{UPDATE_REPO}"
RELEASES_URL = f"{REPOSITORY_URL}/releases"
LATEST_RELEASE_API = f"https://api.github.com/repos/{UPDATE_OWNER}/{UPDATE_REPO}/releases/latest"
USER_AGENT = f"Tidisle/{__version__}"
CHECKSUM_ASSET = "SHA256SUMS.txt"
UPDATE_TEMP_DIR = "TidisleUpdate"

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


class UpdateError(Exception):
    """可以直接展示给用户的更新错误。"""

    def __init__(self, message: str, state: str = "error"):
        super().__init__(message)
        self.state = state


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = _VERSION_RE.match(str(text or "").strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def installer_filename(version: str) -> str:
    return f"tidisle-{version}-windows-x64-setup.exe"


def select_assets(release: dict, version: str) -> tuple[dict | None, dict | None]:
    """从 Release 资产中选出当前版本的 Windows 安装包和 SHA256SUMS.txt。"""
    assets = [asset for asset in release.get("assets", []) if isinstance(asset, dict)]
    by_name = {str(asset.get("name")): asset for asset in assets if asset.get("name")}
    installer = by_name.get(installer_filename(version))
    if installer is None:
        for name, asset in by_name.items():
            low = name.lower()
            if low.startswith("tidisle-") and low.endswith("-windows-x64-setup.exe"):
                installer = asset
                break
    checksum = None
    for name, asset in by_name.items():
        if name.lower() == CHECKSUM_ASSET.lower():
            checksum = asset
            break
    return installer, checksum


def parse_checksums(text: str) -> dict[str, str]:
    """解析 `sha256sum` 风格的校验文件，返回 小写文件名 -> 小写哈希。"""
    result: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            continue
        name = " ".join(parts[1:]).lstrip("*").strip()
        if name:
            result[name.lower()] = parts[0].lower()
    return result


def sha256_file(path: str | os.PathLike) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_sha256(path: str | os.PathLike, expected: str) -> bool:
    return hmac.compare_digest(sha256_file(path), str(expected).lower())


def is_installed_build(root: Path | None = None) -> bool:
    """是否由安装包启动：运行目录自带 runtime，且当前解释器就是它。"""
    root = Path(root) if root is not None else ROOT
    runtime = root / "runtime" / "pythonw.exe"
    try:
        return runtime.is_file() and runtime.resolve() == Path(sys.executable).resolve()
    except OSError:
        return False


def _system_proxy() -> str | None:
    try:
        from ..live.http_util import system_proxy

        return system_proxy()
    except Exception:  # noqa: BLE001
        return None


def _ssl_context() -> ssl.SSLContext:
    """信任 Windows 系统证书存储和 certifi 根证书，保持完整 TLS 校验。

    httpx 默认只信任 certifi；某些本机加速代理的根证书装在 Windows 证书库
    而不是 certifi 里，只信任 certifi 时会报 unable to get local issuer
    certificate。系统上下文会读取 Windows 证书库，同时仍验证证书链与主机名。
    """
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    try:
        import certifi
    except ImportError:
        return context
    try:
        context.load_verify_locations(cafile=certifi.where())
    except (OSError, ssl.SSLError):
        pass
    return context


def _client(timeout, headers: dict | None = None) -> httpx.Client:
    kwargs: dict = {
        "timeout": timeout,
        "follow_redirects": True,
        "headers": headers or {"User-Agent": USER_AGENT},
        "verify": _ssl_context(),
    }
    proxy = _system_proxy()
    if proxy:
        kwargs["proxy"] = proxy
        kwargs["trust_env"] = False
    return httpx.Client(**kwargs)


def _network_message(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"服务器返回 HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "网络请求超时，请稍后重试"
    if isinstance(exc, httpx.TransportError):
        return "无法连接 GitHub，请检查网络或代理"
    return str(exc) or exc.__class__.__name__


class UpdateService(QtCore.QObject):
    """线程安全的更新检查 / 下载状态机；所有状态只在 GUI 线程更新。"""

    changed = QtCore.Signal()
    update_available = QtCore.Signal(dict)
    up_to_date = QtCore.Signal(str)
    check_failed = QtCore.Signal(str)
    check_completed = QtCore.Signal()
    download_progress = QtCore.Signal(int, int)
    download_finished = QtCore.Signal(str)
    download_failed = QtCore.Signal(str)
    download_cancelled = QtCore.Signal()
    install_failed = QtCore.Signal(str)
    quit_requested = QtCore.Signal()

    _checked = QtCore.Signal(object)
    _progress = QtCore.Signal(object)
    _downloaded = QtCore.Signal(object)

    def __init__(
        self,
        parent=None,
        *,
        current_version: str = __version__,
        install_dir: Path | None = None,
        can_install: bool | None = None,
    ):
        super().__init__(parent)
        self.current_version = current_version
        self.install_dir = Path(install_dir) if install_dir is not None else ROOT
        self.can_install = is_installed_build(self.install_dir) if can_install is None else bool(can_install)
        self.state = "idle"
        self.message = "尚未检查更新"
        self.info: dict | None = None
        self.progress_done = 0
        self.progress_total = 0
        self.ready_path: str | None = None
        self.last_checked = 0.0
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        queued = QtCore.Qt.ConnectionType.QueuedConnection
        self._checked.connect(self._on_checked, queued)
        self._progress.connect(self._on_progress, queued)
        self._downloaded.connect(self._on_downloaded, queued)

    # ------------------------------------------------------------------ helpers
    def _set(self, state: str, message: str):
        self.state = state
        self.message = message
        self.changed.emit()

    def _spawn(self, target, *args):
        thread = threading.Thread(target=target, args=args, name="tidisle-update", daemon=True)
        self._thread = thread
        thread.start()

    # ------------------------------------------------------------------ check
    def check(self) -> bool:
        if self.state in ("checking", "available", "downloading", "ready", "installing"):
            return False
        self.info = None
        self.ready_path = None
        self.progress_done = 0
        self.progress_total = 0
        self._cancel.clear()
        self.last_checked = time.time()
        self._set("checking", "正在检查更新…")
        self._spawn(self._check_worker)
        return True

    def _check_worker(self):
        try:
            result = self._fetch_latest()
        except UpdateError as exc:
            self._checked.emit({"ok": False, "state": exc.state, "message": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._checked.emit({"ok": False, "state": "error", "message": _network_message(exc)})
        else:
            self._checked.emit(result)

    def _fetch_latest(self) -> dict:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        timeout = httpx.Timeout(18.0, connect=8.0)
        with _client(timeout, headers=headers) as client:
            response = client.get(LATEST_RELEASE_API)
            if response.status_code == 404:
                return {"ok": True, "not_published": True}
            if response.status_code == 403:
                if response.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in response.text.lower():
                    raise UpdateError("GitHub API 请求过于频繁，请稍后再试")
            response.raise_for_status()
            release = response.json()
        if not isinstance(release, dict):
            raise UpdateError("GitHub 返回了无法识别的发布信息")
        tag_version = parse_version(release.get("tag_name"))
        current = parse_version(self.current_version)
        if tag_version is None:
            raise UpdateError("无法识别最新发布版本号")
        if current is None:
            raise UpdateError("当前版本号格式无效")
        if tag_version <= current:
            return {"ok": True, "latest": ".".join(str(part) for part in tag_version)}

        version = ".".join(str(part) for part in tag_version)
        installer, checksum = select_assets(release, version)
        published = str(release.get("published_at") or "")
        info = {
            "version": version,
            "tag": str(release.get("tag_name") or f"v{version}"),
            "name": str(release.get("name") or f"Tidisle v{version}"),
            "notes": str(release.get("body") or ""),
            "published_at": published,
            "date": published[:10],
            "html_url": str(release.get("html_url") or RELEASES_URL),
            "installer": installer,
            "checksum": checksum,
            "installable": bool(installer and checksum),
            "size": int(installer.get("size") or 0) if installer else 0,
        }
        return {"ok": True, "info": info}

    def _on_checked(self, result: dict):
        if not result.get("ok"):
            self.info = None
            message = result.get("message") or "检查更新失败"
            self._set(result.get("state", "error"), message)
            self.check_failed.emit(message)
            self.check_completed.emit()
            return
        if result.get("not_published"):
            self.info = None
            self._set("not_published", "暂未发布可用版本")
            self.check_completed.emit()
            return
        info = result.get("info")
        if info:
            self.info = info
            self._set("available", f"发现新版本 v{info['version']}")
            self.update_available.emit(info)
            self.check_completed.emit()
            return
        latest = result.get("latest", self.current_version)
        self.info = None
        message = f"已是最新版本 v{latest}"
        self._set("up_to_date", message)
        self.up_to_date.emit(message)
        self.check_completed.emit()

    # ------------------------------------------------------------------ download
    def download(self) -> bool:
        if self.state != "available" or not self.info or not self.info.get("installable"):
            return False
        self._cancel.clear()
        self.progress_done = 0
        self.progress_total = int(self.info.get("size") or 0)
        self._set("downloading", "正在下载更新…")
        self._spawn(self._download_worker, dict(self.info))
        return True

    def cancel_download(self) -> bool:
        if self.state != "downloading":
            return False
        self._cancel.set()
        self.message = "正在取消下载…"
        self.changed.emit()
        return True

    def _download_worker(self, info: dict):
        installer = info.get("installer") or {}
        checksum_asset = info.get("checksum") or {}
        name = str(installer.get("name") or "")
        update_dir = Path(tempfile.gettempdir()) / UPDATE_TEMP_DIR
        part = update_dir / (name + ".part")
        final = update_dir / name
        try:
            if not installer.get("browser_download_url") or not checksum_asset.get("browser_download_url"):
                raise UpdateError("发布包不完整，缺少安装包或 SHA256SUMS.txt")
            update_dir.mkdir(parents=True, exist_ok=True)
            part.unlink(missing_ok=True)
            timeout = httpx.Timeout(connect=15.0, read=60.0, write=30.0, pool=15.0)
            with _client(timeout) as client:
                if self._cancel.is_set():
                    part.unlink(missing_ok=True)
                    self._downloaded.emit({"ok": False, "cancelled": True})
                    return
                response = client.get(checksum_asset["browser_download_url"])
                response.raise_for_status()
                expected = parse_checksums(response.text).get(name.lower())
                if not expected:
                    raise UpdateError("SHA256SUMS.txt 中没有安装包的校验值")
                with client.stream("GET", installer["browser_download_url"]) as response:
                    response.raise_for_status()
                    try:
                        total = int(response.headers.get("Content-Length") or info.get("size") or 0)
                    except (TypeError, ValueError):
                        total = 0
                    done = 0
                    last_emit = 0.0
                    with open(part, "wb") as stream:
                        for chunk in response.iter_bytes(chunk_size=256 * 1024):
                            if self._cancel.is_set():
                                part.unlink(missing_ok=True)
                                self._downloaded.emit({"ok": False, "cancelled": True})
                                return
                            stream.write(chunk)
                            done += len(chunk)
                            now = time.monotonic()
                            if now - last_emit >= 0.1:
                                self._progress.emit({"done": done, "total": total})
                                last_emit = now
                self._progress.emit({"done": done, "total": total})
            if self._cancel.is_set():
                part.unlink(missing_ok=True)
                self._downloaded.emit({"ok": False, "cancelled": True})
                return
            if not verify_sha256(part, expected):
                raise UpdateError("安装包 SHA-256 校验失败，已删除下载文件")
            os.replace(part, final)
            self._downloaded.emit({"ok": True, "path": str(final), "version": info.get("version", "")})
        except UpdateError as exc:
            part.unlink(missing_ok=True)
            self._downloaded.emit({"ok": False, "message": str(exc)})
        except Exception as exc:  # noqa: BLE001
            part.unlink(missing_ok=True)
            self._downloaded.emit({"ok": False, "message": _network_message(exc)})

    def _on_progress(self, payload: dict):
        self.progress_done = int(payload.get("done") or 0)
        self.progress_total = int(payload.get("total") or self.progress_total or 0)
        self.download_progress.emit(self.progress_done, self.progress_total)

    def _on_downloaded(self, result: dict):
        if result.get("cancelled"):
            self.progress_done = 0
            self.progress_total = 0
            self._set("available", "已取消下载")
            self.download_cancelled.emit()
            return
        if not result.get("ok"):
            message = str(result.get("message") or "下载更新失败")
            self.progress_done = 0
            self.progress_total = 0
            self._set("available", f"下载失败：{message}")
            self.download_failed.emit(message)
            return
        self.ready_path = str(result.get("path") or "")
        try:
            self.progress_total = self.progress_total or os.path.getsize(self.ready_path)
        except OSError:
            pass
        self.progress_done = self.progress_total
        version = result.get("version") or (self.info or {}).get("version") or ""
        self._set("ready", f"新版本 v{version} 已下载并通过 SHA-256 校验")
        self.download_finished.emit(self.ready_path)

    # ------------------------------------------------------------------ install
    def _install_error(self, message: str):
        self.message = message
        self.changed.emit()
        self.install_failed.emit(message)

    def _write_install_script(self) -> Path:
        update_dir = Path(tempfile.gettempdir()) / UPDATE_TEMP_DIR
        update_dir.mkdir(parents=True, exist_ok=True)
        installer = Path(self.ready_path or "")
        helper = update_dir / "install-update.ps1"
        log = update_dir / "install.log"
        launcher = self.install_dir / "Tidisle.exe"
        if launcher.is_file():
            app_exe = launcher
            app_script = None
        else:
            app_exe = self.install_dir / "runtime" / "pythonw.exe"
            app_script = self.install_dir / "run.pyw"

        def quote(value) -> str:
            return "'" + str(value).replace("'", "''") + "'"

        lines: list[str] = [
            "$ErrorActionPreference = 'Stop'",
            f"$pidToWait = {os.getpid()}",
            f"$installer = {quote(installer)}",
            f"$installDir = {quote(self.install_dir)}",
            f"$appExe = {quote(app_exe)}",
            f"$log = {quote(log)}",
        ]
        if app_script is not None:
            lines.append(f"$appScript = {quote(app_script)}")
        lines += [
            "try {",
            "    while (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }",
            "    $argLine = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS ' + ('/DIR=\"' + $installDir + '\" ') + ('/LOG=\"' + $log + '\"')",
            "    $p = Start-Process -FilePath $installer -ArgumentList $argLine -Wait -PassThru",
            "    if ($p.ExitCode -ne 0) { throw ('安装程序退出码 ' + $p.ExitCode) }",
        ]
        if app_script is not None:
            lines.append("    Start-Process -FilePath $appExe -ArgumentList ('-B \"' + $appScript + '\"') -WorkingDirectory $installDir")
        else:
            lines.append("    Start-Process -FilePath $appExe -WorkingDirectory $installDir")
        lines += [
            "} catch {",
            "    $_.Exception.Message | Out-File -LiteralPath $log -Append -Encoding utf8",
            "    try {",
            "        Add-Type -AssemblyName System.Windows.Forms",
            "        [System.Windows.Forms.MessageBox]::Show(('Tidisle 更新安装失败：' + $_.Exception.Message + '。可手动运行：' + $installer), 'Tidisle 更新', 'OK', 'Error') | Out-Null",
            "    } catch {}",
            "}",
        ]
        helper.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        return helper

    def install(self) -> bool:
        if not self.can_install:
            self._install_error("当前为源码运行，无法自动安装更新")
            return False
        if self.state != "ready" or not self.ready_path or not Path(self.ready_path).is_file():
            self._install_error("没有已下载的更新可安装")
            return False
        powershell = _powershell_exe()
        if powershell is None:
            self._install_error("找不到 Windows PowerShell，无法启动安装")
            return False
        try:
            helper = self._write_install_script()
            creationflags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(
                [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(helper)],
                cwd=str(helper.parent),
                creationflags=creationflags,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except Exception as exc:  # noqa: BLE001
            self._install_error(f"无法启动更新安装：{exc}")
            return False
        self._set("installing", "正在重启并安装…")
        self.quit_requested.emit()
        return True

    def stop(self):
        self._cancel.set()


def _powershell_exe() -> str | None:
    candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("powershell")
