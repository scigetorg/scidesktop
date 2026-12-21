"""Tornado handler for JupyterLab launcher links (drop-ins and operator env vars)."""

import json
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlparse, urlsplit

from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join
from tornado.web import authenticated

LINKS_ENV = "SCIDESKTOP_LAUNCHER_LINKS"
LINKS_DIR = Path("/etc/scidesktop/launcher-links.d")
ALLOWED_ICONS = {"webknossos", "openmetadata", "external", "app", "eessi"}


def _valid_http_url(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    if not url or len(url) > 2048 or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        return None
    try:
        parsed = urlparse(url)
        _ = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return url


def _valid_session_path(raw: object) -> str | None:
    """Validate a path relative to the Jupyter server's base_url (e.g. 'ai-ready/')."""
    if not isinstance(raw, str):
        return None
    path = raw.strip()
    if (
        not path
        or len(path) > 2048
        or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in path)
    ):
        return None
    if path.startswith("/") or "\\" in path or "://" in path:
        return None
    try:
        parsed = urlsplit(path)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    for seg in parsed.path.split("/"):
        decoded = unquote(seg)
        if decoded in {".", ".."} or "/" in decoded or "\\" in decoded:
            return None
    return path


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-") or "link"


def _normalize_item(
    item: object,
    idx: int,
    seen_ids: set[str],
    allow_session_path: bool = False,
    env: dict[str, str] | os._Environ[str] | None = None,
    log=None,
) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    title = title.strip()[:80]

    if allow_session_path and "env" in item:
        env_name = item.get("env")
        if not isinstance(env_name, str) or not env_name.strip():
            if log is not None:
                log.warning("launcher-links: ignoring drop-in entry with invalid env")
            return None
        env_name = env_name.strip()
        raw_url = (env or {}).get(env_name, "")
        if not isinstance(raw_url, str) or not raw_url.strip():
            return None
        session_path = None
        url = _valid_http_url(raw_url)
        if not url:
            if log is not None:
                log.warning("launcher-links: ignoring invalid %s", env_name)
            return None
    else:
        session_path = _valid_session_path(item.get("path")) if allow_session_path else None
        url = None if session_path else _valid_http_url(item.get("url"))
        if not session_path and not url:
            return None

    category = item.get("category")
    if not isinstance(category, str) or not category.strip():
        category = "Scidesktop"
    else:
        category = category.strip()[:60]
    caption = item.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        caption = f"Open {title}"
    else:
        caption = caption.strip()[:200]
    icon = item.get("icon")
    if not isinstance(icon, str) or icon not in ALLOWED_ICONS:
        icon = "app" if session_path else "external"
    icon_url = _valid_session_path(item.get("icon_url")) if allow_session_path else None

    raw_id = item.get("id")
    base_id = _slug(raw_id) if isinstance(raw_id, str) and raw_id.strip() else _slug(title)
    link_id = base_id
    suffix = 2
    while link_id in seen_ids:
        link_id = f"{base_id}-{suffix}"
        suffix += 1
    seen_ids.add(link_id)

    rank = item.get("rank")
    if not isinstance(rank, int) or isinstance(rank, bool):
        rank = 30 + idx

    entry = {
        "id": link_id,
        "title": title,
        "caption": caption,
        "category": category,
        "icon": icon,
        "rank": rank,
    }
    if session_path:
        entry["path"] = session_path
    else:
        entry["url"] = url
    if icon_url:
        entry["icon_url"] = icon_url
    return entry


def collect_links(environ=None, log=None, links_dir: Path | str | None = LINKS_DIR) -> list[dict]:
    """Read validated launcher links from drop-ins and the container environment."""
    env = os.environ if environ is None else environ
    links: list[dict] = []
    seen_ids: set[str] = set()

    if links_dir is not None:
        dropin_dir = Path(links_dir)
        if dropin_dir.is_dir():
            for path in sorted(dropin_dir.glob("*.json")):
                if not path.is_file():
                    continue
                try:
                    parsed = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    if log is not None:
                        log.warning("launcher-links: ignoring malformed drop-in %s", path)
                    continue
                items = [parsed] if isinstance(parsed, dict) else parsed if isinstance(parsed, list) else []
                for idx, item in enumerate(items):
                    entry = _normalize_item(item, idx, seen_ids, allow_session_path=True, env=env, log=log)
                    if entry is not None:
                        links.append(entry)

    raw_json = env.get(LINKS_ENV, "").strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
        except ValueError:
            if log is not None:
                log.warning("launcher-links: ignoring malformed %s JSON", LINKS_ENV)
            parsed = []
        if not isinstance(parsed, list):
            if log is not None:
                log.warning("launcher-links: %s must be a JSON array", LINKS_ENV)
            parsed = []
        for idx, item in enumerate(parsed):
            entry = _normalize_item(item, idx, seen_ids, allow_session_path=False)
            if entry is not None:
                links.append(entry)
    return links


class LauncherLinksHandler(APIHandler):
    """Return the validated external launcher links configured for this session."""

    @authenticated
    @authorized(action="read", resource="status")
    def get(self):
        self.set_header("Cache-Control", "no-store")
        self.finish(json.dumps({"links": collect_links(log=self.log)}))


def setup_handlers(web_app, log=None):
    base_url = web_app.settings.get("base_url", "/")
    route = re.escape(url_path_join(base_url, "scidesktop-launcher-links", "links")) + r"$"
    web_app.add_handlers(r".*", [(route, LauncherLinksHandler)])
