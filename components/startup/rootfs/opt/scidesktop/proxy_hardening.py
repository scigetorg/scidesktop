"""Shared CSRF, cookie-boundary, and CORS hardening helpers for jupyter-server-proxy.

jupyter-server-proxy checks the notebook server's login on every request, but
leaves cross-site origin verification and session-cookie isolation to each
proxied backend. These helpers mirror t3_code_proxy.py so proxied services get
consistent protection:

- Mutating HTTP requests (anything outside GET/HEAD/OPTIONS) authenticated by
  browser cookie must carry an Origin header accepted by the Jupyter handler;
  token-authenticated API clients are unaffected.
- Jupyter session cookies (Cookie, X-XSRFToken) are cleared before forwarding
  unless a backend manages its own cookies (e.g. Airflow).
- Backend Access-Control-Allow-Origin (and optionally Set-Cookie) headers are
  stripped from proxied responses.
"""

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _proxy_handler(label):
    from jupyter_server.base.call_context import CallContext

    handler = CallContext.get(CallContext.JUPYTER_HANDLER)
    if handler is None:
        raise RuntimeError(f"{label}: no request handler is asking for the proxy's headers")
    return handler


def require_own_origin(handler, label="Proxied service"):
    """Refuse a cookie-authenticated mutating request unless Origin is allowed."""
    from tornado.web import HTTPError

    request = handler.request
    if request.method in SAFE_METHODS or handler.token_authenticated:
        return
    if request.headers.get("Origin") is None or not handler.check_origin():
        raise HTTPError(403, f"{label} accepts changes from this session's own pages only")


def make_request_headers(extra_headers=None, *, strip_cookies=True, label="Proxied service"):
    """Build a jupyter-server-proxy request_headers_override callable."""
    base = {"X-XSRFToken": ""}
    if strip_cookies:
        base["Cookie"] = ""
    if extra_headers:
        base.update(extra_headers)

    def request_headers():
        require_own_origin(_proxy_handler(label), label=label)
        return dict(base)

    return request_headers


def make_rewrite_response(*, strip_set_cookie=True):
    """Build a jupyter-server-proxy rewrite_response hook that strips CORS/Set-Cookie."""
    headers_to_strip = ("Access-Control-Allow-Origin", "Set-Cookie") if strip_set_cookie else (
        "Access-Control-Allow-Origin",
    )

    def rewrite_response(response):
        for header in headers_to_strip:
            if header in response.headers:
                del response.headers[header]

    return rewrite_response
