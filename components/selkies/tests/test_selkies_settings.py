"""Streaming settings of the desktop in components/selkies."""
import json

from harness.probes import http


def test_selkies_streams_websockets_without_mode_switch_or_turbo(session):
    code, body = http(session, "/desktop/api/status", "-L", timeout=180, user=None)
    assert code == "200", f"/desktop/api/status: HTTP {code}: {body[:300]}"
    status = json.loads(body)
    assert status["current_mode"] == "websockets", status
    assert status["enable_dual_mode"] is False, status
    env = session.out(
        "tr '\\0' '\\n' </proc/$(pgrep -o -f -- 'selkies --addr=')/environ", user=None, login=False
    )
    env_lines = set(env.splitlines())
    assert "SELKIES_VIDEO_STREAMING_MODE=false" in env_lines, env
    assert "SELKIES_UI_TITLE=SciDesktop" in env_lines, env
    assert "SELKIES_UI_SHOW_LOGO=false" in env_lines, env
    assert "SELKIES_GAMEPAD_ENABLED=false|locked" in env_lines, env
    assert "SELKIES_UI_SIDEBAR_SHOW_GAMEPADS=false" in env_lines, env
    assert "SELKIES_UI_SIDEBAR_SHOW_GAMING_MODE=false" in env_lines, env

    html_code, html = http(session, "/desktop/", "-L", timeout=60, user=None)
    assert html_code == "200" and "<title>SciDesktop</title>" in html, (
        f"/desktop/: HTTP {html_code}: {html[:300]}"
    )


def test_selkies_honors_disable_downloads_env(new_session):
    """SCIDESKTOP_DISABLE_DOWNLOADS=true enforces server-side 403 on Selkies
    file-download, browse, archive, and print-to-browser endpoints."""
    s = new_session(
        memory="4g",
        env={"SCIDESKTOP_DISABLE_DOWNLOADS": "true"},
    )
    code, body = http(s, "/desktop/api/status", "-L", timeout=180, user=None)
    assert code == "200", f"/desktop/api/status: HTTP {code}: {body[:300]}"

    env_lines = set(
        s.out(
            "tr '\\0' '\\n' </proc/$(pgrep -o -f -- 'selkies --addr=')/environ",
            user=None,
            login=False,
        ).splitlines()
    )
    assert "SELKIES_FILE_TRANSFERS=none" in env_lines, env_lines
    assert "SELKIES_PRINTING_ENABLED=false|locked" in env_lines, env_lines
    assert "SELKIES_ENABLE_BINARY_CLIPBOARD=false|locked" in env_lines, env_lines
    assert "SELKIES_UI_SIDEBAR_SHOW_FILES=false|locked" in env_lines, env_lines

    for path in (
        "/desktop/api/file-manager/browse",
        "/desktop/api/file-manager/zip?path=.",
        "/desktop/api/files/",
        "/desktop/api/print/test.pdf",
    ):
        rc, resp = http(s, path, timeout=30, user=None)
        assert rc == "403" and "disabled" in resp.lower(), (
            f"Expected HTTP 403 disabled for {path} with downloads disabled, got {rc}: {resp[:200]}"
        )
