from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from .models import SourceInput, unresolved_response
from .web import WebMetadataResolver
from .zotero import ZoteroLocalClient


class AutoResolver:
    mode = "auto"

    def __init__(
        self,
        *,
        zotero_url: str = "http://127.0.0.1:23119/api",
        library: str = "users/0",
        launch_zotero: bool = True,
        web_first: bool = True,
        use_zotero: bool = True,
        cache_dir: str | None = None,
        use_cache: bool = True,
    ):
        self.zotero = ZoteroLocalClient(base_url=zotero_url, library=library)
        self.web = WebMetadataResolver(cache_dir=cache_dir, use_cache=use_cache)
        self.launch_zotero = launch_zotero
        self.web_first = web_first
        self.use_zotero = use_zotero

    def resolve(self, source: SourceInput, *, style: str = "apa", create_minimal: bool = False) -> dict:
        attempts = []
        if self.web_first:
            web_result = self.web.resolve(source, style=style, create_minimal=create_minimal)
            attempts.append(_attempt_summary(web_result))
            if web_result["status"] == "resolved":
                web_result["mode"] = "auto"
                web_result["resolved_by"] = "web-metadata"
                web_result["attempts"] = attempts
                return web_result

        if not self.use_zotero:
            return {
                **unresolved_response(
                    source,
                    mode="auto",
                    message="Could not resolve through public web metadata.",
                ),
                "attempts": attempts,
            }

        local_result = self.zotero.resolve(source, style=style, create_minimal=create_minimal)
        attempts.append(_attempt_summary(local_result))
        if local_result["status"] == "resolved":
            local_result["mode"] = "auto"
            local_result["resolved_by"] = "local-zotero"
            local_result["attempts"] = attempts
            return local_result

        if self.launch_zotero and _looks_unreachable(local_result):
            launched = launch_zotero()
            attempts.append({"mode": "zotero-launch", "status": "launched" if launched else "not-found"})
            if launched:
                time.sleep(3)
                retry_result = self.zotero.resolve(source, style=style, create_minimal=create_minimal)
                attempts.append(_attempt_summary(retry_result))
                if retry_result["status"] == "resolved":
                    retry_result["mode"] = "auto"
                    retry_result["resolved_by"] = "local-zotero-after-launch"
                    retry_result["attempts"] = attempts
                    return retry_result

        if not self.web_first:
            web_result = self.web.resolve(source, style=style, create_minimal=create_minimal)
            attempts.append(_attempt_summary(web_result))
            if web_result["status"] == "resolved":
                web_result["mode"] = "auto"
                web_result["resolved_by"] = "web-metadata"
                web_result["attempts"] = attempts
                return web_result

        return {
            **unresolved_response(
                source,
                mode="auto",
                message="Could not resolve through public web metadata, local Zotero, or Zotero auto-launch.",
            ),
            "attempts": attempts,
        }

    def bibliography(self, item_keys: list[str], *, style: str = "apa") -> dict:
        return self.zotero.bibliography(item_keys, style=style)


def launch_zotero() -> bool:
    executable = find_zotero_executable()
    if not executable:
        return False
    subprocess.Popen([str(executable)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def find_zotero_executable() -> Path | None:
    env_path = os.environ.get("ZOTERO_PATH")
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))

    path_match = shutil.which("zotero") or shutil.which("zotero.exe")
    if path_match:
        candidates.append(Path(path_match))

    for env_name in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(env_name)
        if root:
            candidates.append(Path(root) / "Zotero" / "zotero.exe")
            candidates.append(Path(root) / "Programs" / "Zotero" / "zotero.exe")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _looks_unreachable(result: dict) -> bool:
    return result["status"] == "unresolved" and "Could not reach Zotero local API" in result.get("message", "")


def _attempt_summary(result: dict) -> dict:
    return {
        "mode": result.get("mode"),
        "status": result.get("status"),
        "message": result.get("message"),
    }
