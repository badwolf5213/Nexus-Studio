# SPDX-License-Identifier: GPL-2.0-or-later
"""Aurora Nexus update discovery and fail-closed package staging."""
import json
from queue import Queue
import re
import threading
import time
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
                               "size": int(asset.get("size", 0)), "url": url})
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
                row = layout.row()
                row.enabled = False
                row.operator("wm.aurora_update_install", text="Update", icon='IMPORT')
            except (ValueError, TypeError):
                layout.label(text="Release metadata is invalid.", icon='ERROR')
        url = context.scene.get("aurora_update_url", "")
        if url.startswith("https://github.com/badwolf5213/Aurora-Nexus/releases/"):
            layout.operator("wm.url_open", text="View Release Notes").url = url
        for line in context.scene.get("aurora_update_notes", "").splitlines()[:18]:
            layout.label(text=line[:90])
        layout.label(text="Development channel reports source commits only.")
        layout.label(text="Installs require trusted signatures; no production signing identity is configured.", icon='ERROR')


classes = (WM_OT_aurora_update_check, WM_OT_aurora_update_install, VIEW3D_PT_aurora_updates)
