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
    assert "SELKIES_VIDEO_STREAMING_MODE=false" in env.splitlines(), env
