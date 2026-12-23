"""Launcher link collection, domain webapps mapping, and connectivity probing.

Pure stdlib module so checkout unit tests run without Jupyter Server installed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlparse, urlsplit
import urllib.request

LINKS_ENV = "SCIDESKTOP_LAUNCHER_LINKS"
FLAVOUR_ENV = "SCIDESKTOP_FLAVOUR"
WEBAPPS_URL_ENV = "SCIDESKTOP_WEBAPPS_URL"
LINKS_DIR = Path("/etc/scidesktop/launcher-links.d")
ALLOWED_ICONS = {"webknossos", "openmetadata", "webapps", "external", "app", "eessi"}

WEBAPPS_DISABLE_VALUES = frozenset({"0", "false", "no", "off", "none"})
DEFAULT_WEBAPPS = (
    "https://webapps.sciget.org/",
    "Open SciGet Webapps in a new browser tab",
)
# Authoritative catalogues listed at https://webapps.sciget.org/.
# Images without a dedicated subdomain (scidesktop, molecularimagingdesktop,
# mrseqdesktop, molecularmodelingdesktop, engineeringdesktop, astronomydesktop, or
# future flavours) fall back to DEFAULT_WEBAPPS.
FLAVOUR_WEBAPPS: dict[str, tuple[str, str]] = {
    "scidesktop": DEFAULT_WEBAPPS,
    "neurodesktop": (
        "https://webapps.neurodesk.org/",
        "Open Neurodesk Webapps in a new browser tab",
    ),
    "microdesktop": (
        "https://microscopyapps.sciget.org/",
        "Open Microscopy Webapps in a new browser tab",
    ),
    "datadesktop": (
        "https://datascienceapps.sciget.org/",
        "Open Data Science Webapps in a new browser tab",
    ),
    "dermdesktop": (
        "https://dermatologyapps.sciget.org/",
        "Open Dermatology Webapps in a new browser tab",
    ),
    "genomicsdesktop": (
        "https://genomicsapps.sciget.org/",
        "Open Genomics Webapps in a new browser tab",
    ),
    "preclinicaldesktop": (
        "https://preclinicalapps.sciget.org/",
        "Open Preclinical Webapps in a new browser tab",
    ),
    "omopdesktop": (
        "https://omopapps.sciget.org/",
        "Open OMOP Webapps in a new browser tab",
    ),
    "molecularimagingdesktop": DEFAULT_WEBAPPS,
    "mrseqdesktop": DEFAULT_WEBAPPS,
    "molecularmodelingdesktop": DEFAULT_WEBAPPS,
    "engineeringdesktop": DEFAULT_WEBAPPS,
    "astronomydesktop": DEFAULT_WEBAPPS,
}

PROBE_TIMEOUT_SECONDS = 3.0
PROBE_ONLINE_TTL_SECONDS = 300.0
PROBE_OFFLINE_TTL_SECONDS = 60.0
_PROXY_ENV_KEYS = (
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _proxy_fingerprint(env: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple(
        (key, env[key])
        for key in _PROXY_ENV_KEYS
        if isinstance(env.get(key), str) and env[key]
    )


def _proxies_from_env(env: Mapping[str, str]) -> dict[str, str] | None:
    if env is os.environ:
        return None
    proxies: dict[str, str] = {}
    for scheme in ("http", "https"):
        val = env.get(f"{scheme}_proxy") or env.get(f"{scheme.upper()}_PROXY")
        if isinstance(val, str) and val.strip():
            proxies[scheme] = val.strip()
    return proxies


def _probe_url_once(
    url: str,
    timeout: float = PROBE_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True if *url* responds to a HEAD request over verified HTTP(S)."""
    effective_env = os.environ if env is None else env
    proxies = _proxies_from_env(effective_env)
    proxy_handler = (
        urllib.request.ProxyHandler()
        if proxies is None
        else urllib.request.ProxyHandler(proxies)
    )
    opener = urllib.request.build_opener(proxy_handler, _NoRedirectHandler())
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "scidesktop-launcher-links"},
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= status < 400
    except HTTPError as err:
        # 3xx (with redirects disabled) or 405 Method Not Allowed still proves
        # verified reachability to the target server.
        return err.code in {301, 302, 303, 307, 308, 405}
    except (URLError, OSError, TimeoutError, ssl.SSLError, HTTPException, ValueError):
        return False


class _ConnectivityCache:
    """Single-flight, TTL-cached connectivity prober with hard thread timeout.

    Running each probe in a daemon thread lets the caller enforce a hard
    timeout even when glibc's synchronous ``getaddrinfo()`` hangs on a
    blackholed DNS server in an air-gapped environment.
    """

    def __init__(
        self,
        probe_fn: Callable[[str, float, Mapping[str, str]], bool] = _probe_url_once,
        online_ttl: float = PROBE_ONLINE_TTL_SECONDS,
        offline_ttl: float = PROBE_OFFLINE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._probe_fn = probe_fn
        self._online_ttl = online_ttl
        self._offline_ttl = offline_ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[float, bool]] = {}
        self._inflight: dict[tuple[str, tuple[tuple[str, str], ...]], threading.Event] = {}

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._inflight.clear()

    def _fresh_cached(
        self, key: tuple[str, tuple[tuple[str, str], ...]]
    ) -> bool | None:
        cached = self._cache.get(key)
        if cached is None:
            return None
        checked_at, reachable = cached
        ttl = self._online_ttl if reachable else self._offline_ttl
        if self._clock() - checked_at < ttl:
            return reachable
        return None

    def _start_or_get_event(
        self,
        key: tuple[str, tuple[tuple[str, str], ...]],
        url: str,
        timeout: float,
        env: Mapping[str, str],
    ) -> tuple[bool | None, threading.Event | None]:
        with self._lock:
            fresh = self._fresh_cached(key)
            if fresh is not None:
                return fresh, None
            event = self._inflight.get(key)
            if event is not None:
                return None, event
            event = threading.Event()
            self._inflight[key] = event

        env_snapshot = env if env is os.environ else dict(env)

        def _worker() -> None:
            reachable = False
            try:
                reachable = bool(self._probe_fn(url, timeout, env_snapshot))
            except Exception:
                reachable = False
            finally:
                with self._lock:
                    self._cache[key] = (self._clock(), reachable)
                    if self._inflight.get(key) is event:
                        self._inflight.pop(key, None)
                    event.set()

        thread = threading.Thread(
            target=_worker,
            name="scidesktop-webapps-probe",
            daemon=True,
        )
        thread.start()
        return None, event

    def warm(
        self,
        url: str,
        timeout: float = PROBE_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
    ) -> None:
        effective_env = os.environ if env is None else env
        key = (url, _proxy_fingerprint(effective_env))
        self._start_or_get_event(key, url, timeout, effective_env)

    def is_reachable(
        self,
        url: str,
        timeout: float = PROBE_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
    ) -> bool:
        effective_env = os.environ if env is None else env
        key = (url, _proxy_fingerprint(effective_env))
        fresh, event = self._start_or_get_event(key, url, timeout, effective_env)
        if fresh is not None:
            return fresh
        assert event is not None
        if not event.wait(timeout=timeout):
            return False
        with self._lock:
            cached = self._cache.get(key)
            return bool(cached[1]) if cached is not None else False


_CONNECTIVITY_CACHE = _ConnectivityCache()


def is_url_reachable(
    url: str,
    timeout: float = PROBE_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True if *url* is reachable from this environment (TTL-cached)."""
    return _CONNECTIVITY_CACHE.is_reachable(url, timeout=timeout, env=env)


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


def resolve_webapps_target(
    env: Mapping[str, str], log=None
) -> tuple[str, str, bool] | None:
    """Resolve the Webapps link as ``(url, caption, require_connectivity)``.

    Precedence:
    1. ``SCIDESKTOP_WEBAPPS_URL`` set to a disable token (``no``/``off``/``false``/``0``/``none``)
       disables the tile without probing the network.
    2. ``SCIDESKTOP_WEBAPPS_URL`` set to an HTTP(S) URL overrides the default
       and is shown unconditionally (like other operator-configured URLs).
       An invalid non-empty value fails closed and hides the tile.
    3. Otherwise, when ``SCIDESKTOP_FLAVOUR`` is set, maps the desktop flavour
       to its SciGet/Neurodesk Webapps catalogue (falling back to
       ``https://webapps.sciget.org/``) and requires internet connectivity.
    """
    raw_override = env.get(WEBAPPS_URL_ENV)
    if isinstance(raw_override, str) and raw_override.strip():
        cleaned = raw_override.strip()
        if cleaned.lower() in WEBAPPS_DISABLE_VALUES:
            return None
        url = _valid_http_url(cleaned)
        if not url:
            if log is not None:
                log.warning("launcher-links: ignoring invalid %s", WEBAPPS_URL_ENV)
            return None
        return url, "Open Webapps in a new browser tab", False

    raw_flavour = env.get(FLAVOUR_ENV)
    if not isinstance(raw_flavour, str) or not raw_flavour.strip():
        return None
    flavour = raw_flavour.strip().lower()
    url, caption = FLAVOUR_WEBAPPS.get(flavour, DEFAULT_WEBAPPS)
    return url, caption, True


def warm_webapps_connectivity(
    environ: Mapping[str, str] | None = None,
    log=None,
) -> None:
    """Start a background connectivity probe for the default Webapps URL."""
    env = os.environ if environ is None else environ
    resolved = resolve_webapps_target(env, log=log)
    if resolved is None:
        return
    url, _, require_connectivity = resolved
    if require_connectivity:
        _CONNECTIVITY_CACHE.warm(url, env=env)


def _normalize_item(
    item: object,
    idx: int,
    seen_ids: set[str],
    allow_session_path: bool = False,
    env: Mapping[str, str] | None = None,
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


def collect_links(
    environ: Mapping[str, str] | None = None,
    log=None,
    links_dir: Path | str | None = LINKS_DIR,
    connectivity_check: Callable[[str], bool] | None = None,
) -> list[dict]:
    """Read validated launcher links from drop-ins, flavour defaults, and env."""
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

    if "webapps" not in seen_ids:
        resolved = resolve_webapps_target(env, log=log)
        if resolved is not None:
            url, caption, require_connectivity = resolved
            if require_connectivity:
                checker = (
                    connectivity_check
                    if connectivity_check is not None
                    else (lambda target: is_url_reachable(target, env=env))
                )
                reachable = bool(checker(url))
            else:
                reachable = True
            if reachable:
                entry = _normalize_item(
                    {
                        "id": "webapps",
                        "title": "Webapps",
                        "caption": caption,
                        "category": "Scidesktop",
                        "icon": "webapps",
                        "rank": 15,
                        "url": url,
                    },
                    0,
                    seen_ids,
                    allow_session_path=False,
                    env=env,
                    log=log,
                )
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
