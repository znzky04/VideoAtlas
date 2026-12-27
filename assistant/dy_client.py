"""Optional, user-initiated Douyin CLI integration. Only the official CLI handles login."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import urllib.request

import common as c
from common import WatchError

VERSION = "1.0.12"
ARCHIVE = "douyin-open-cli-1.0.12-linux-amd64.tar.gz"
ARCHIVE_SHA = "a8b0ab5a509578f9fcf4fa7539afb4931a71bdec45dd77859fd4316bb6ca7cf1"
BINARY_SHA = "fb01fbaaed5d8bb638c1f20701897f5d7d8102a9492298110ae8c92e256df6f8"
RELEASE = "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/" + ARCHIVE
MAX_ARCHIVE = 20_000_000
DISTRO_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")
SETUP_HINT = "尚未配置抖音账号工具。请按 docs/douyin.md 运行 dy-setup，或使用「已有链接或清单」。"
HOME_RE = re.compile(r"/dev/shm/videoatlas-dy\.[A-Za-z0-9]{10}")
SCOPE = "user.video.engagement.records"
# Fixed commands only. The program and the SDK's files live in a private tmpfs directory.
# Windows retains the official distribution archive and a pointer, never the SDK files.
CHECK = """
set -eu
umask 077
test "$(id -u)" != 0
test "$(stat -f -c %T /dev/shm)" = tmpfs
"""
PROBE = CHECK + """
test "$(uname -m)" = x86_64
test -w /dev/shm
for utility in tar gzip timeout sha256sum mktemp; do command -v "$utility" >/dev/null; done
if grep -Eq '^[^ ]+ /dev/shm [^ ]+ ([^ ]*,)?noexec(,| )' /proc/self/mounts; then exit 82; fi
printf '%s  %s\n' "$2" "$1" | sha256sum --check --status
tar -xOzf "$1" douyin-open-cli | sha256sum | grep -q "^$3 "
"""
INSTALL = CHECK + """
printf '%s  %s\n' "$2" "$1" | sha256sum --check --status
home=$(mktemp -d /dev/shm/videoatlas-dy.XXXXXXXXXX)
cd "$home"
tar -xzf "$1" douyin-open-cli
chmod 700 douyin-open-cli
printf '%s\n' "$home"
"""
EXEC = CHECK + """
export HOME="$1" TMPDIR="$1"
shift
test -d "$HOME" || exit 81
test ! -L "$HOME"
cd "$HOME"
test "$(stat -c %a:%u .)" = "700:$(id -u)"
test -f ./douyin-open-cli && test ! -L ./douyin-open-cli
printf '%s  douyin-open-cli\n' "$1" | sha256sum --check --status || exit 83
shift
limit=45
if [ "$1" = video ] && [ "$2" = text ]; then limit=100; fi
exec timeout "$limit" ./douyin-open-cli "$@"
"""
ERRORS = {
    "AUTH_DEVICE_UNAVAILABLE": "抖音未完成设备注册，无法出码。请检查本机网络和官方客户端。",
    "AUTH_REQUIRED": "抖音授权已失效，请重新点击更新并扫码。",
    "AUTH_REFRESH_FAILED": "抖音暂时未能续期，保留已有授权和资料。请稍后手动重试。",
    "AUTH_SCOPE_INSUFFICIENT": "当前授权没有收藏访问权限，请检查手机上确认的权限。",
    "AUTH_LOGIN_EXPIRED": "扫码已过期，请重新点击更新。",
    "AUTH_PENDING_EXPIRED": "扫码已过期，请重新点击更新。",
    "AUTH_LOGIN_CANCELED": "已取消登录，未更新收藏。",
    "REQUEST_TIMEOUT": "抖音响应超时，本次未更新。",
    "REQUEST_CANCELED": "本次请求已取消，未更新收藏。",
}


class LoginRequired(WatchError):
    pass


def _configuration():
    cfg = c.load(c.STORE / "douyin-client.json", {})
    name = cfg.get("distro")
    if (not isinstance(name, str) or not DISTRO_RE.fullmatch(name)
            or type(cfg.get("useNobody")) is not bool or cfg.get("version") != VERSION):
        raise WatchError(SETUP_HINT)
    return cfg


def configured():
    """Local UI hint only. No WSL process, login or network request."""
    try:
        _configuration()
        return True
    except WatchError:
        return False


def _wsl(script, *arguments, config=None):
    cfg = _configuration() if config is None else config
    user = ["--user", "nobody"] if cfg["useNobody"] else []
    wsl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe"
    try:
        result = subprocess.run([str(wsl), "-d", cfg["distro"], *user, "--cd", "/",
                                 "--exec", "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C.UTF-8",
                                 "/bin/sh", "-c", script, "videoatlas", *arguments],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=110 if arguments[2:4] == ("video", "text") else 55,
                                creationflags=c.CREATE_FLAGS)
    except (OSError, subprocess.TimeoutExpired):
        raise WatchError("本机抖音工具无法启动或等待超时。请检查 WSL 是否可用。") from None
    if result.returncode in (124, 137):
        raise WatchError("抖音响应超时，未取得本次结果。")
    if len(result.stdout) > c.MAX_FILE:
        raise WatchError("抖音单次响应过大，未更新。")
    return result.returncode, result.stdout


def _download():
    # Only the explicit dy-setup command may retrieve the versioned, pinned archive.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(RELEASE, timeout=35) as response:
            if response.status != 200:
                raise WatchError("官方客户端暂不可用。请查看 docs/douyin.md。")
            return response.read(MAX_ARCHIVE + 1)
    except (OSError, http.client.HTTPException):
        raise WatchError("未能下载官方客户端。请检查网络，或按 docs/douyin.md 使用 --archive。") from None


def _archive():
    return c.STORE / ("douyin-official-" + VERSION) / ARCHIVE


def _source(path):
    if not c.confined(path, c.STORE) or not re.fullmatch(r"[a-zA-Z]:", path.drive):
        raise WatchError("请从 Windows 本机磁盘中的项目目录运行抖音工具。")
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


def setup(distro, archive=None):
    """Prepare an optional local dependency. Never sign in, query favorites or install a distro."""
    if not DISTRO_RE.fullmatch(distro):
        raise WatchError("请用 wsl -l -v 核对发行版名称，例如 Ubuntu-24.04。")
    if os.name != "nt":
        raise WatchError("此账号接入仅适用于 Windows 与 x86_64 WSL 2。仍可离线导入清单。")
    dest = _archive()
    source = _source(dest)
    cfg = dict(distro=distro, version=VERSION, useNobody=False)
    code, uid = _wsl("id -u", config=cfg)
    if code or not uid.strip().isdigit():
        raise WatchError("未找到可用的 WSL 发行版，请运行 wsl -l -v 检查名称。")
    # Use the normal WSL user for the private home and UNC image viewer. On a
    # root-default distribution, run only the packaged client as nobody.
    cfg["useNobody"] = int(uid.strip()) == 0
    if _home() and (not configured() or _configuration() != cfg):
        raise WatchError("切换发行版前，请先在原环境运行 dy-logout 退出本机授权。")
    c.guard(1_000_000)
    if archive is not None or not (dest.is_file() and dest.stat().st_size <= MAX_ARCHIVE
                                   and c.digest(dest) == ARCHIVE_SHA):
        c.guard(MAX_ARCHIVE)
        if archive is None:
            data = _download()
        else:
            path = Path(archive).absolute()
            if not c.local_file(path) or path.stat().st_size > MAX_ARCHIVE:
                raise WatchError("请指定从抖音官方渠道取得的 Linux x64 压缩包。")
            with path.open("rb") as fp:
                data = fp.read(MAX_ARCHIVE + 1)
        if len(data) > MAX_ARCHIVE or hashlib.sha256(data).hexdigest() != ARCHIVE_SHA:
            raise WatchError("客户端校验失败。没有安装，请从官方渠道核对版本和文件。")
        c.atomic(dest, data)
    code, _ = _wsl(PROBE, source, ARCHIVE_SHA, BINARY_SHA, config=cfg)
    if code == 82:
        raise WatchError("当前 WSL 的 /dev/shm 不允许执行客户端。可使用本机清单，或选择其他兼容的发行版。")
    if code:
        raise WatchError("WSL 环境检查失败。请核对 x86_64、/dev/shm、磁盘挂载和官方安装包。")
    c.dump(c.STORE / "douyin-client.json", cfg)
    return {"status": "configured", "version": VERSION}


def _home():
    home = c.load(c.STORE / "douyin-runtime.json", {}).get("home", "")
    return home if isinstance(home, str) and HOME_RE.fullmatch(home) else ""


def _install():
    _configuration()
    archive = _archive()
    source = _source(archive)
    c.guard(1_000_000)
    if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE or c.digest(archive) != ARCHIVE_SHA:
        raise WatchError("找不到核验通过的官方抖音客户端，请检查本机安装。")
    code, output = _wsl(INSTALL, source, ARCHIVE_SHA)
    home = output.decode("ascii", "replace").strip()
    if code or not HOME_RE.fullmatch(home):
        raise WatchError("本机抖音客户端准备失败。请检查 WSL 与官方安装包。")
    c.dump(c.STORE / "douyin-runtime.json", {"home": home})
    return home


def call(*args):
    """One official invocation. Never echo a raw response, a CLI diagnostic or credentials."""
    home = _home()
    create = args == ("auth", "login", "--begin")
    if not home and not create:
        raise LoginRequired("本机当前没有抖音授权。请点击更新后扫码。")
    code, raw = _wsl(EXEC, home, BINARY_SHA, *args) if home else (81, b"")
    if code == 81:
        if not create:
            raise LoginRequired("临时登录环境已结束，请重新点击更新并扫码。")
        code, raw = _wsl(EXEC, _install(), BINARY_SHA, *args)
    if code == 83:
        raise WatchError("运行中的官方客户端版本或文件已变化，已停止调用。请按 docs/douyin.md 核对版本与授权。")
    if code == 126:
        raise WatchError("WSL 无法执行抖音客户端。请检查 /dev/shm 的执行权限，或使用本机清单。")
    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict):
            raise ValueError
    except (ValueError, RecursionError):
        raise WatchError("未读到有效的抖音响应。请检查本机工具和网络。") from None
    if code or envelope.get("ok") is not True:
        detail = envelope.get("error")
        reason = detail.get("code") if isinstance(detail, dict) else None
        if reason == "AUTH_REQUIRED":
            raise LoginRequired(ERRORS[reason])
        if not isinstance(reason, str) or not re.fullmatch(r"[A-Z0-9_]{2,64}", reason):
            reason = "UNKNOWN"
        raise WatchError(ERRORS.get(reason, f"抖音未完成请求（{reason}）。未改动收藏。"))
    data = envelope.get("data")
    if not isinstance(data, dict):
        raise WatchError("抖音响应格式有变化，未改动收藏。")
    return data


def _qr_path(value):
    home = _home()
    if not home or not isinstance(value, str) or not value.startswith(home + "/"):
        raise WatchError("未取得本机扫码图。")
    p = PurePosixPath(value)
    if ".." in p.parts or not re.fullmatch(r"/[a-zA-Z0-9._/-]{1,500}\.png", value):
        raise WatchError("无法验证扫码图位置。")
    return Path(r"\\wsl.localhost") / _configuration()["distro"] / Path(*p.parts[1:])


def qr_bytes(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 500_000:
        raise WatchError("扫码图已失效，请重新点击更新。")
    raw = path.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise WatchError("未取得有效扫码图。")
    return raw


def status(*, identify=False):
    try:
        info = call("auth", "status")
    except LoginRequired:
        return dict(active=False, needsScan=True)
    missing = info.get("missing_scopes") or []
    if not isinstance(missing, list) or not all(isinstance(s, str) for s in missing):
        raise WatchError("无法核实抖音授权范围，未请求收藏。")
    expired = info.get("token_expired") is True
    logged_in = info.get("logged_in") is True
    usable = ((logged_in or expired) and info.get("credential_status") != "missing"
              and SCOPE not in missing and not info.get("scope_metadata_missing"))
    result = dict(active=usable and logged_in and not expired, needsScan=not usable)
    # One library per account. Keep only a local comparison value, never the account ID.
    identity = info.get("open_id")
    if identify and isinstance(identity, str) and identity:
        result["binding"] = hashlib.sha256(("VideoAtlas/dy/" + identity).encode()).hexdigest()
    return result


def login(confirm=False, *, identify=False, renew=False):
    """Return sanitized status only. Confirmation is a distinct user action."""
    if not confirm and not renew:
        info = status(identify=identify)
        if not info["needsScan"]:
            if not info["active"] and not identify:
                return {"status": "renew-on-use", "active": False, "needsScan": False}
            return _ready(info, identify)
    data = call("auth", "login", "--complete" if confirm else "--begin")
    if data.get("status") == "success":
        info = status(identify=identify)
        if not info["active"]:
            raise WatchError("尚未确认抖音收藏授权，未读取收藏。")
        return _ready(info, identify)
    if data.get("status") != "pending":
        raise WatchError("抖音未确认授权。请重新点击更新检查登录状态。")
    try:
        expires = datetime.fromisoformat(data["expires_at"])
        if not expires.tzinfo or expires <= datetime.now(timezone.utc):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise WatchError("扫码已失效，请重新点击更新。") from None
    pending = dict(status="pending", expires=expires.astimezone().isoformat(timespec="seconds"))
    if not confirm or data.get("qr_image_path"):
        pending["image"] = str(_qr_path(data.get("qr_image_path")))
    return pending


def _ready(info, identify):
    if identify and not info.get("binding"):
        raise WatchError("未能核实本机授权账号，为避免不同账号的收藏混在一起，已停止查询。")
    return {"status": "ready", "binding": info["binding"]} if identify else {"status": "ready"}


def logout():
    """Only invoked by an explicit user request. Let the official client clear its own state."""
    if _home():
        try:
            call("auth", "logout")
        except LoginRequired:
            pass
        try:
            info = call("auth", "status")
        except LoginRequired:
            info = {"logged_in": False, "credential_status": "missing"}
        if info.get("logged_in") is not False or info.get("credential_status") != "missing":
            raise WatchError("无法确认退出结果，请稍后检查本机授权。")
        (c.STORE / "douyin-runtime.json").unlink(missing_ok=True)
    return {"status": "signed-out"}
