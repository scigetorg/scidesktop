"""Shared CSRF, cookie-boundary, and CORS hardening helpers for jupyter-server-proxy.

jupyter-server-proxy checks the notebook server's login on every request, but
leaves cross-site origin verification and session-cookie isolation to each
proxied backend. These helpers mirror t3_code_proxy.py so proxied services get
consistent protection:

- Mutating HTTP requests (anything outside GET/HEAD/OPTIONS) authenticated by
  browser cookie must carry a same-host Origin header (matching request.host
  even if ServerApp.allow_origin is permissive) accepted by the Jupyter
  handler; token-authenticated API clients are unaffected.
- Jupyter session cookies (Cookie, X-XSRFToken) are cleared before forwarding,
  or filtered to an explicit per-backend allowlist (e.g. Airflow's `_token`).
- Backend Access-Control-Allow-Origin (and Set-Cookie, or non-allowlisted
  Set-Cookie headers) are stripped from proxied responses.
"""

from urllib.parse import urlsplit

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _proxy_handler(label):
    from jupyter_server.base.call_context import CallContext

    handler = CallContext.get(CallContext.JUPYTER_HANDLER)
    if handler is None:
        raise RuntimeError(f"{label}: no request handler is asking for the proxy's headers")
    return handler


def _normalize_host_port(host, scheme):
    """Normalize host[:port] by lowercasing and eliding default http/https ports."""
    if not host:
        return ""
    try:
        parsed = urlsplit(f"{scheme or 'http'}://{host}")
    except ValueError:
        return ""
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return host.lower()
    try:
        port = parsed.port
    except ValueError:
        return ""
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    if ":" in hostname:
        hostname = f"[{hostname}]"
    return f"{hostname}:{port}" if port is not None else hostname


def _origin_matches_request_host(origin, request):
    """Return True when *origin*'s host[:port] matches *request.host*."""
    host = getattr(request, "host", None)
    if not host:
        # Minimal mock requests without `.host` rely on handler.check_origin().
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    req_scheme = getattr(request, "protocol", None) or parts.scheme
    origin_norm = _normalize_host_port(parts.netloc, parts.scheme)
    req_norm = _normalize_host_port(host, req_scheme)
    return bool(origin_norm) and origin_norm == req_norm


def require_own_origin(handler, label="Proxied service"):
    """Refuse a cookie-authenticated mutating request unless Origin is allowed."""
    from tornado.web import HTTPError

    request = handler.request
    if request.method in SAFE_METHODS or handler.token_authenticated:
        return
    origin = request.headers.get("Origin")
    if origin is None or not _origin_matches_request_host(origin, request):
        raise HTTPError(403, f"{label} accepts changes from this session's own pages only")
    try:
        origin_allowed = handler.check_origin()
    except ValueError:
        origin_allowed = False
    if not origin_allowed:
        raise HTTPError(403, f"{label} accepts changes from this session's own pages only")


def _filter_cookie_header(raw_cookie, allowed_names):
    """Keep only cookie pairs whose name is in *allowed_names*."""
    if not raw_cookie:
        return ""
    kept = []
    for part in raw_cookie.split(";"):
        piece = part.strip()
        if not piece or "=" not in piece:
            continue
        name, _ = piece.split("=", 1)
        if name.strip() in allowed_names:
            kept.append(piece)
    return "; ".join(kept)


def make_request_headers(
    extra_headers=None,
    *,
    strip_cookies=True,
    allow_cookies=None,
    label="Proxied service",
):
    """Build a jupyter-server-proxy request_headers_override callable."""
    allowed = frozenset(allow_cookies) if allow_cookies else None
    base = {"X-XSRFToken": ""}
    if strip_cookies and not allowed:
        base["Cookie"] = ""
    if extra_headers:
        base.update(extra_headers)

    def request_headers():
        handler = _proxy_handler(label)
        require_own_origin(handler, label=label)
        headers = dict(base)
        if allowed is not None:
            raw = handler.request.headers.get("Cookie", "")
            headers["Cookie"] = _filter_cookie_header(raw, allowed)
        return headers

    return request_headers


def _set_cookie_name(value):
    first = value.split(";", 1)[0]
    if "=" not in first:
        return ""
    return first.split("=", 1)[0].strip()


def make_rewrite_response(*, strip_set_cookie=True, allow_cookies=None):
    """Build a jupyter-server-proxy rewrite_response hook that strips CORS/Set-Cookie."""
    allowed = frozenset(allow_cookies) if allow_cookies else None

    def rewrite_response(response):
        headers = response.headers
        if "Access-Control-Allow-Origin" in headers:
            del headers["Access-Control-Allow-Origin"]
        if allowed is not None:
            if hasattr(headers, "get_list"):
                existing = headers.get_list("Set-Cookie")
                if existing:
                    del headers["Set-Cookie"]
                    for val in existing:
                        if _set_cookie_name(val) in allowed:
                            headers.add("Set-Cookie", val)
            elif "Set-Cookie" in headers:
                val = headers["Set-Cookie"]
                if isinstance(val, list):
                    kept = [v for v in val if _set_cookie_name(v) in allowed]
                    if kept:
                        headers["Set-Cookie"] = kept
                    else:
                        del headers["Set-Cookie"]
                elif _set_cookie_name(str(val)) not in allowed:
                    del headers["Set-Cookie"]
        elif strip_set_cookie and "Set-Cookie" in headers:
            del headers["Set-Cookie"]

    return rewrite_response
