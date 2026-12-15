# SPDX-License-Identifier: GPL-2.0-or-later
"""Aurora Nexus update discovery and fail-closed package staging."""
import json
import hashlib
import os
from pathlib import Path
from queue import Queue
import re
import threading
import time
from urllib.parse import unquote, urlparse
import urllib.error
import urllib.request

import bpy
from bpy.props import EnumProperty
from bpy.types import Operator, Panel
from . import aurora_modules as modules
from . import aurora_nexus_identity as identity

RELEASES = "https://api.github.com/repos/badwolf5213/Aurora-Nexus/releases?per_page=30"
DEVELOPMENT_COMMITS = "https://api.github.com/repos/badwolf5213/Aurora-Nexus/commits?sha=main&per_page=1"
MAX_RESPONSE = 1_000_000
_worker = None
_worker_lock = threading.Lock()
_download_worker = None
_download_cancel = None
_download_lock = threading.Lock()
MAX_UPDATE_BYTES = 4 * 1024 * 1024 * 1024


def _request(url):
    if not url.startswith("https://api.github.com/repos/badwolf5213/Aurora-Nexus/"):
        raise RuntimeError("Unexpected update service endpoint.")
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "Aurora-Nexus",
    })
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as exc:
        raise RuntimeError("GitHub returned HTTP %d." % exc.code) from None
    except (OSError, TimeoutError):
        raise RuntimeError("Release service is unavailable.") from None
    if len(raw) > MAX_RESPONSE:
        raise RuntimeError("Release response exceeded size limit.")
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("Release service returned invalid data.") from None


def development_revision():
    """Return public source information; this is not a downloadable update."""
    data = _request(DEVELOPMENT_COMMITS)
    if not isinstance(data, list) or not data:
        raise RuntimeError("GitHub returned no development commits.")
    item = data[0]
    sha = item.get("sha", "") if isinstance(item, dict) else ""
    url = item.get("html_url", "") if isinstance(item, dict) else ""
    message = item.get("commit", {}).get("message", "") if isinstance(item, dict) else ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or url != "https://github.com/badwolf5213/Aurora-Nexus/commit/" + sha:
        raise RuntimeError("GitHub returned invalid development revision data.")
    return {"sha": sha, "url": url, "message": str(message)[:2000]}


def _version(tag):
    match = re.search(r"(?:aurora[-_ ]?nexus[-_ ]?)?v?(\d+)\.(\d+)\.(\d+)(?:[-+.]?(alpha|beta|preview)(?:[.-]?(\d+))?)?", tag, re.I)
    if not match:
        return None
    major, minor, patch, channel, serial = match.groups()
    return tuple(map(int, (major, minor, patch))) + ((channel or "stable").lower(), int(serial or 0))


def _package_version_text(version):
    if not isinstance(version, (tuple, list)) or len(version) < 5:
        return ""
    base = ".".join(str(part) for part in version[:3])
    if version[3] == "stable":
        return base
    if version[3] == "alpha":
        return base + "-alpha." + str(version[4])
    return ""


def releases(channel="stable"):
    data = _request(RELEASES)
    if not isinstance(data, list):
        raise RuntimeError("GitHub returned an invalid release list.")
    result = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = str(item.get("tag_name", ""))
        version = _version(tag)
        if not version or not tag.lower().startswith(("aurora-nexus", "nexus", "v1.")):
            continue
        prerelease = bool(item.get("prerelease")) or version[3] != "stable"
        if channel == "stable" and prerelease:
            continue
        if channel in {"preview", "beta"} and not prerelease:
            continue
        assets = []
        for asset in item.get("assets", []):
            if not isinstance(asset, dict):
                continue
            url = asset.get("browser_download_url", "")
            if url.startswith("https://github.com/badwolf5213/Aurora-Nexus/releases/download/"):
                assets.append({"name": str(asset.get("name", ""))[:240],
                               "size": int(asset.get("size", 0)), "url": url,
                               "digest": str(asset.get("digest", ""))[:80]})
        result.append({
            "version": version, "tag": tag, "name": str(item.get("name") or tag)[:240],
            "url": str(item.get("html_url", "")), "published": str(item.get("published_at", "")),
            "notes": str(item.get("body", ""))[:8000], "assets": assets,
            "channel": "preview" if prerelease else "stable",
        })
    return sorted(result, key=lambda item: item["version"], reverse=True)


def _check_worker(channel, result):
    try:
        if channel == "development":
            result.put(("ok", development_revision()))
        else:
            current = _version(identity.VERSION)
            candidate = next((item for item in releases(channel)
                              if current and item["version"] > current), None)
            result.put(("ok", candidate))
    except (RuntimeError, ValueError, TypeError) as exc:
        result.put(("error", str(exc)[:180]))


def _download_file(url, name, expected_size, digest, version, directory, cancel, result):
    """Download one explicitly selected release package with local resume support."""
    part = Path(directory) / (version + "-" + name + ".part")
    final = Path(directory) / (version + "-" + name)
    try:
        offset = part.stat().st_size if part.is_file() else 0
        if offset > expected_size:
            raise RuntimeError("Partial download is larger than the published package size.")
        expected_digest = digest.removeprefix("sha256:").lower()
        if offset == expected_size:
            hasher = hashlib.sha256()
            with part.open("rb") as existing:
                while True:
                    chunk = existing.read(1024 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
            if expected_digest and hasher.hexdigest() != expected_digest:
                raise RuntimeError("Resumed package does not match the published digest.")
            os.replace(part, final)
            result.put(("complete", str(final), expected_size, bool(expected_digest)))
            return
        headers = {"User-Agent": "Aurora-Nexus", "Accept": "application/octet-stream"}
        if offset:
            headers["Range"] = "bytes=%d-" % offset
        request = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=20)
        except urllib.error.HTTPError as exc:
            raise RuntimeError("Package host returned HTTP %d." % exc.code) from None
        with response:
            status = getattr(response, "status", response.getcode())
            if offset and status == 206:
                content_range = response.headers.get("Content-Range", "")
                if not re.fullmatch(r"bytes %d-\d+/%d" % (offset, expected_size), content_range):
                    raise RuntimeError("Package host returned an invalid resume range.")
                mode = "ab"
            elif status == 200:
                offset = 0
                mode = "wb"
            else:
                raise RuntimeError("Package host does not support a safe download response.")
            hasher = hashlib.sha256()
            if offset:
                with part.open("rb") as existing:
                    while True:
                        chunk = existing.read(1024 * 1024)
                        if not chunk:
                            break
                        hasher.update(chunk)
            received = offset
            result.put(("progress", received, expected_size))
            with part.open(mode) as output:
                while True:
                    if cancel.is_set():
                        result.put(("cancelled", str(part)))
                        return
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > expected_size or received > MAX_UPDATE_BYTES:
                        raise RuntimeError("Package download exceeded the published size limit.")
                    output.write(chunk)
                    hasher.update(chunk)
                    result.put(("progress", received, expected_size))
                output.flush()
                os.fsync(output.fileno())
        if received != expected_size:
            raise RuntimeError("Download ended early; the partial file is preserved for resume.")
        if expected_digest and (not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or
                                hasher.hexdigest() != expected_digest):
            raise RuntimeError("Published package digest does not match the downloaded bytes.")
        os.replace(part, final)
        result.put(("complete", str(final), expected_size, bool(expected_digest)))
    except (OSError, RuntimeError, urllib.error.URLError, ValueError) as exc:
        result.put(("error", str(exc)[:180]))


class WM_OT_aurora_update_download(Operator):
    bl_idname = "wm.aurora_update_download"
    bl_label = "Download Signed Update Package"
    bl_description = "Download a published Aurora Nexus update package; installation remains signature-gated"
    url: bpy.props.StringProperty(options={'HIDDEN'})
    asset_name: bpy.props.StringProperty(options={'HIDDEN'})
    expected_size: bpy.props.StringProperty(options={'HIDDEN'})
    digest: bpy.props.StringProperty(options={'HIDDEN'})
    version: bpy.props.StringProperty(options={'HIDDEN'})

    def execute(self, context):
        global _download_worker, _download_cancel
        parsed = urlparse(self.url)
        try:
            expected_size = int(self.expected_size)
        except (TypeError, ValueError):
            expected_size = 0
        if (parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.query or parsed.fragment or
                not parsed.path.startswith("/badwolf5213/Aurora-Nexus/releases/download/") or
                unquote(parsed.path.rsplit("/", 1)[-1]) != self.asset_name or
                not self.asset_name.endswith(".aurora-update.zip") or
                Path(self.asset_name).name != self.asset_name or "/" in self.asset_name or "\\" in self.asset_name or
                expected_size <= 0 or expected_size > MAX_UPDATE_BYTES or
                not re.fullmatch(r"\d+\.\d+\.\d+(?:-alpha\.\d+)?", self.version)):
            self.report({'ERROR'}, "Only bounded Aurora Nexus signed update packages can be downloaded.")
            return {'CANCELLED'}
        directory = bpy.utils.user_resource('CONFIG', path="aurora_nexus/updates", create=True)
        if not directory:
            self.report({'ERROR'}, "Could not create the Aurora Nexus update cache.")
            return {'CANCELLED'}
        with _download_lock:
            if _download_worker is not None and _download_worker.is_alive():
                self.report({'INFO'}, "An update download is already running.")
                return {'CANCELLED'}
            result = Queue()
            cancel = threading.Event()
            _download_cancel = cancel
            _download_worker = threading.Thread(
                target=_download_file,
                args=(self.url, self.asset_name, expected_size, self.digest, self.version,
                      directory, cancel, result), daemon=True)
            _download_worker.start()
        scene = context.scene
        scene["aurora_update_download_status"] = "Starting download..."
        scene["aurora_update_download_progress"] = 0.0
        scene_pointer = scene.as_pointer()

        def poll_download():
            try:
                current_scene = next((item for item in bpy.data.scenes if item.as_pointer() == scene_pointer), None)
            except ReferenceError:
                current_scene = None
            if current_scene is None:
                return None
            latest = None
            while not result.empty():
                latest = result.get()
            if latest is None:
                return 0.25
            if latest[0] == "progress":
                _, received, total = latest
                current_scene["aurora_update_download_progress"] = received / max(total, 1)
                current_scene["aurora_update_download_status"] = "Downloading: %.1f / %.1f MiB" % (
                    received / (1024 * 1024), total / (1024 * 1024))
                return 0.25
            if latest[0] == "complete":
                _, package, size, checked_digest = latest
                current_scene["aurora_update_download_progress"] = 1.0
                current_scene["aurora_update_download_status"] = (
                    "Downloaded %s (%s digest checked). Install remains signature-gated." %
                    (Path(package).name, "release" if checked_digest else "updater"))
            elif latest[0] == "cancelled":
                current_scene["aurora_update_download_status"] = "Download paused; partial data is retained for resume."
            else:
                current_scene["aurora_update_download_status"] = "Download failed: " + latest[1]
            return None

        bpy.app.timers.register(poll_download, first_interval=0.25)
        return {'FINISHED'}


class WM_OT_aurora_update_cancel_download(Operator):
    bl_idname = "wm.aurora_update_cancel_download"
    bl_label = "Pause Update Download"

    def execute(self, context):
        if _download_cancel is None or _download_worker is None or not _download_worker.is_alive():
            self.report({'INFO'}, "No update download is active.")
            return {'CANCELLED'}
        _download_cancel.set()
        context.scene["aurora_update_download_status"] = "Pausing after the current network read..."
        return {'FINISHED'}


class WM_OT_aurora_update_check(Operator):
    bl_idname = "wm.aurora_update_check"
    bl_label = "Check for Aurora Nexus Updates"
    channel: EnumProperty(items=(
        ("stable", "Stable", "Published stable releases"),
        ("preview", "Preview", "Published preview and alpha releases"),
        ("development", "Development", "Latest public main source commit; no installable package"),
    ), default="stable")

    def execute(self, context):
        global _worker
        channel = self.channel
        with _worker_lock:
            if _worker is not None and _worker.is_alive():
                self.report({'INFO'}, "An update check is already running.")
                return {'CANCELLED'}
            result = Queue()
            _worker = threading.Thread(target=_check_worker, args=(channel, result), daemon=True)
            _worker.start()
        context.scene["aurora_update_status"] = "Checking %s channel..." % channel.title()
        scene_pointer = context.scene.as_pointer()

        def finish_check():
            if result.empty():
                return 0.2
            try:
                scene = next((item for item in bpy.data.scenes if item.as_pointer() == scene_pointer), None)
            except ReferenceError:
                scene = None
            if scene is None:
                return None
            status, payload = result.get()
            if status == "error":
                scene["aurora_update_status"] = "Check failed: " + payload
                return None
            scene["aurora_update_channel"] = channel
            scene["aurora_update_checked"] = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
            if channel == "development":
                scene["aurora_update_status"] = "Latest main source: %s (source only; no installable update)" % payload["sha"][:12]
                scene["aurora_update_notes"] = payload["message"]
                scene["aurora_update_url"] = payload["url"]
                scene["aurora_update_candidate"] = ""
            elif payload:
                scene["aurora_update_status"] = "Update available: " + payload["tag"]
                scene["aurora_update_notes"] = payload["name"] + "\n" + payload["notes"]
                scene["aurora_update_url"] = payload["url"]
                scene["aurora_update_candidate"] = json.dumps(payload)
            else:
                scene["aurora_update_status"] = "No newer release found"
                scene["aurora_update_notes"] = ""
                scene["aurora_update_url"] = ""
                scene["aurora_update_candidate"] = ""
            return None

        bpy.app.timers.register(finish_check, first_interval=0.2)
        return {'FINISHED'}


class WM_OT_aurora_update_install(Operator):
    bl_idname = "wm.aurora_update_install"
    bl_label = "Update Aurora Nexus"
    bl_description = "Install only a package with a trusted Aurora release signature"

    def execute(self, _context):
        self.report({'ERROR'}, "Update installation is locked: no trusted production signing identity or signed release packages are published.")
        return {'CANCELLED'}


class VIEW3D_PT_aurora_updates(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "OpenSim Studio"
    bl_label = "Aurora Nexus Updates"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return modules.enabled("updates")

    def draw(self, context):
        layout = self.layout
        layout.label(text="Installed version: " + identity.VERSION)
        layout.operator_menu_enum("wm.aurora_update_check", "channel", text="Check for Updates")
        layout.label(text=context.scene.get("aurora_update_status", "Not checked"))
        checked = context.scene.get("aurora_update_checked", "Never")
        layout.label(text="Last checked: " + checked)
        candidate = context.scene.get("aurora_update_candidate", "")
        if candidate:
            try:
                info = json.loads(candidate)
                size = sum(max(0, int(asset.get("size", 0))) for asset in info.get("assets", []))
                layout.label(text="Published release assets: %s" % ("%.1f MiB" % (size / (1024 * 1024)) if size else "none"))
                layout.label(text="Published: " + str(info.get("published", "Unknown"))[:40])
                for asset in info.get("assets", []):
                    package_version = _package_version_text(info.get("version", ()))
                    if package_version and str(asset.get("name", "")).endswith(".aurora-update.zip"):
                        row = layout.row()
                        operator = row.operator("wm.aurora_update_download", text="Download " + asset["name"][:48], icon='IMPORT')
                        operator.url = asset["url"]
                        operator.asset_name = asset["name"]
                        operator.expected_size = str(int(asset.get("size", 0)))
                        operator.digest = asset.get("digest", "")
                        operator.version = package_version
                row = layout.row()
                row.enabled = False
                row.operator("wm.aurora_update_install", text="Update", icon='IMPORT')
            except (ValueError, TypeError):
                layout.label(text="Release metadata is invalid.", icon='ERROR')
        url = context.scene.get("aurora_update_url", "")
        download_status = context.scene.get("aurora_update_download_status", "")
        if download_status:
            layout.label(text=download_status[:120])
            progress = context.scene.get("aurora_update_download_progress", 0.0)
            if 0.0 < progress < 1.0:
                layout.progress(factor=progress, type='BAR', text="Download")
            if _download_worker is not None and _download_worker.is_alive():
                layout.operator("wm.aurora_update_cancel_download", text="Pause Download", icon='PAUSE')
        if url.startswith("https://github.com/badwolf5213/Aurora-Nexus/releases/"):
            layout.operator("wm.url_open", text="View Release Notes").url = url
        for line in context.scene.get("aurora_update_notes", "").splitlines()[:18]:
            layout.label(text=line[:90])
        layout.label(text="Development channel reports source commits only.")
        layout.label(text="Installs require trusted signatures; no production signing identity is configured.", icon='ERROR')


classes = (WM_OT_aurora_update_check, WM_OT_aurora_update_download,
           WM_OT_aurora_update_cancel_download, WM_OT_aurora_update_install, VIEW3D_PT_aurora_updates)
