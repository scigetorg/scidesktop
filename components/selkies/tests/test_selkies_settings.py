"""Streaming settings of the desktop in components/selkies."""
import json

from harness.probes import http


def selkies_options(session):
    """Read just the desktop controls, leaving credentials out of failure reports."""
    settings = session.out(
        r"""tr '\0' '\n' </proc/$(pgrep -o -f -- 'selkies --addr=')/environ |
            grep -E '^SELKIES_(UI_|GAMEPAD_|ENABLE_|AUDIO_|VIDEO_|FILE_TRANSFERS=|PRINTING_)'""",
        user=None, login=False,
    )
    return dict(line.split("=", 1) for line in settings.splitlines())


def test_selkies_streams_websockets_without_mode_switch_or_turbo(session):
    code, body = http(session, "/desktop/api/status", "-L", timeout=180, user=None)
    assert code == "200", f"/desktop/api/status: HTTP {code}: {body[:300]}"
    status = json.loads(body)
    assert status["current_mode"] == "websockets", status
    assert status["enable_dual_mode"] is False, status
    options = selkies_options(session)
    assert options["SELKIES_VIDEO_STREAMING_MODE"] == "false"
    assert options["SELKIES_UI_TITLE"] == "SciDesktop"
    assert options["SELKIES_UI_SHOW_LOGO"] == "false"
    assert options["SELKIES_GAMEPAD_ENABLED"] == "false|locked"
    assert options["SELKIES_UI_SIDEBAR_SHOW_GAMEPADS"] == "false"
    assert options["SELKIES_UI_SIDEBAR_SHOW_GAMING_MODE"] == "false"
    for player in (2, 3, 4):
        assert options[f"SELKIES_ENABLE_PLAYER{player}"] == "false"
    for key in (
        "SELKIES_AUDIO_ENABLED", "SELKIES_ENABLE_CLIPBOARD",
        "SELKIES_UI_SIDEBAR_SHOW_CLIPBOARD", "SELKIES_UI_SIDEBAR_SHOW_VIDEO_SETTINGS",
        "SELKIES_UI_SIDEBAR_SHOW_SCREEN_SETTINGS", "SELKIES_UI_SIDEBAR_SHOW_AUDIO_SETTINGS",
        "SELKIES_UI_SIDEBAR_SHOW_SHORTCUTS",
    ):
        assert options.get(key, "").split("|")[0] != "false", key

    html_code, html = http(session, "/desktop/", "-L", timeout=60, user=None)
    assert html_code == "200" and "<title>SciDesktop</title>" in html, (
        f"/desktop/: HTTP {html_code}: {html[:300]}"
    )


def test_selkies_honors_disable_downloads_env(new_session):
    """SCIDESKTOP_DISABLE_DOWNLOADS=true enforces server-side 403 on Selkies
    file-download, browse, archive, and print-to-browser endpoints."""
    s = new_session(
        memory="4g",
        env={"SCIDESKTOP_DISABLE_DOWNLOADS": "true", "SELKIES_UI_TITLE": "Lab desktop"},
    )
    code, body = http(s, "/desktop/api/status", "-L", timeout=180, user=None)
    assert code == "200", f"/desktop/api/status: HTTP {code}: {body[:300]}"

    options = selkies_options(s)
    assert options["SELKIES_UI_TITLE"] == "Lab desktop"
    assert options["SELKIES_FILE_TRANSFERS"] == "none"
    assert options["SELKIES_PRINTING_ENABLED"] == "false|locked"
    assert options["SELKIES_ENABLE_BINARY_CLIPBOARD"] == "false|locked"
    assert options["SELKIES_UI_SIDEBAR_SHOW_FILES"] == "false|locked"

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
