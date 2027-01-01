#!/usr/bin/env python3
"""Checkout unit tests for Jupyter AI compatibility patches and lock alignment."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
JUPYTER_ENV = ROOT / "components" / "jupyter-env"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


chat_patcher = _load(
    "jupyter_ai_chat_commands_compat",
    JUPYTER_ENV / "patches" / "jupyter_ai_chat_commands_compat.py",
)
acp_patcher = _load(
    "acp_client_workarounds",
    JUPYTER_ENV / "patches" / "acp_client_workarounds.py",
)

UPSTREAM_CHAT_CHUNK = (
    'const m=[{id:"@jupyter-ai/chat-commands:plugin",autoStart:!0,'
    + chat_patcher.ACTIVATE_BEFORE
    + '},{id:"@jupyter-ai/core:file-command-plugin",autoStart:!0},'
    + '{id:"@jupyter-ai/core:slash-command-plugin",autoStart:!0}];'
)

UPSTREAM_EXTENSION_APP = """\
class JaiChatCommandsExtension:
    name = "jupyter_ai_chat_commands"
    handlers = [
        (r"jupyter-ai-chat-commands/get-example/?", RouteHandler)
    ]
"""

UPSTREAM_DEFAULT_ACP_CLIENT = """\
class DefaultACPClient:
    def _handle_agent_message_chunk(self, session_id, update):
        text = update.text
        persona.log.info(f"agent_message_chunk: {len(text)} chars")

    async def session_update(self, session_id, update):
        if persona:
            persona.log.info(
                f"session_update: {type(update).__name__} for session {session_id}"
            )
"""

UPSTREAM_TOOL_CALL_MANAGER = """\
class ToolCallManager:
    def handle_start(self, session_id, update, persona):
        kind_str = update.kind
        persona.log.info(
            f"tool_call_start: id={update.tool_call_id} title={update.title!r}"
            f" kind={kind_str}"
        )

    def handle_progress(self, session_id, update, persona):
        status_str = update.status
        persona.log.info(
            f"tool_call_progress: id={update.tool_call_id} title={update.title!r}"
            f" status={status_str}"
        )
"""


def _parse_conda_lock(path: Path) -> dict[str, str]:
    pkgs: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("https://"):
            continue
        fn = line.rsplit("/", 1)[-1].split("#")[0]
        parts = fn.rsplit("-", 2)
        if len(parts) == 3:
            pkgs[parts[0].lower().replace("_", "-")] = parts[1]
    return pkgs


class ChatCommandsCompatPatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name)
        self.extension = self.prefix / chat_patcher.EXTENSION
        self.static = self.extension / "static"
        self.static.mkdir(parents=True)

        chunk_sha = hashlib.sha256(UPSTREAM_CHAT_CHUNK.encode()).hexdigest()
        entry_text = (
            f'j.u=e=>""+e+"."+"{chunk_sha[:20]}"+".js?v="+"{chunk_sha[:20]}";'
            f'm={{1845:()=>h("default","@jupyter/chat",!1,[2,0,17,0])}};'
        )
        entry_sha = hashlib.sha256(entry_text.encode()).hexdigest()
        self.chunk = self.static / f"996.{chunk_sha[:20]}.js"
        self.entry = self.static / f"remoteEntry.{entry_sha[:20]}.js"
        self.chunk.write_text(UPSTREAM_CHAT_CHUNK, encoding="utf-8")
        self.entry.write_text(entry_text, encoding="utf-8")
        self.package = self.extension / "package.json"
        self.package.write_text(
            json.dumps(
                {
                    "name": "@jupyter-ai/chat-commands",
                    "dependencies": {"@jupyter/chat": "^0.17.0"},
                    "jupyterlab": {"_build": {"load": f"static/{self.entry.name}"}},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        self.server_app = self.prefix / "extension_app.py"
        self.server_app.write_text(UPSTREAM_EXTENSION_APP, encoding="utf-8")

        for name, value in (("CHUNK_SHA256", chunk_sha), ("ENTRY_SHA256", entry_sha)):
            p = patch.object(chat_patcher, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_main(self):
        with patch("sys.argv", ["patch", str(self.prefix), str(self.server_app)]):
            return chat_patcher.main()

    def test_patch_preserves_commands_and_removes_example_route(self):
        self.assertEqual(self.run_main(), 0)
        chunk, = self.static.glob("996.*.js")
        chunk_text = chunk.read_text(encoding="utf-8")
        self.assertNotIn("get-example", chunk_text)
        self.assertIn("@jupyter-ai/core:file-command-plugin", chunk_text)
        self.assertIn("@jupyter-ai/core:slash-command-plugin", chunk_text)
        self.assertEqual(_load("extension_app", self.server_app).JaiChatCommandsExtension.handlers, [])
        self.assertFalse(chat_patcher.patch_server_extension(self.server_app))

    def test_manifest_loads_rehashed_chunk_and_compatible_chat_versions(self):
        self.assertEqual(self.run_main(), 0)
        pkg = json.loads(self.package.read_text(encoding="utf-8"))
        self.assertEqual(pkg["dependencies"]["@jupyter/chat"], ">=0.17.0 <1")
        entry = self.extension / pkg["jupyterlab"]["_build"]["load"]
        digest = hashlib.sha256(entry.read_bytes()).hexdigest()[:20]
        self.assertEqual(entry.name, f"remoteEntry.{digest}.js")
        self.assertFalse(self.entry.exists())

        # Evaluate the patched loader and webpack's range predicate together.
        script = (
            "const j = {}, h = (scope, name, eager, range) => range; let m;\n"
            + entry.read_text(encoding="utf-8")
            + r"""
const t=e=>{var r=e=>e.split(".").map(e=>+e==e?+e:e),t=/^([^-+]+)?(?:-([^+]+))?(?:\+(.+))?$/.exec(e),n=t[1]?r(t[1]):[];return t[2]&&(n.length++,n.push.apply(n,r(t[2]))),t[3]&&(n.push([]),n.push.apply(n,r(t[3]))),n};
const o=(e,r)=>{if(0 in e){r=t(r);var n=e[0],a=n<0;a&&(n=-n-1);for(var i=0,u=1,l=!0;;u++,i++){var s,d,c=u<e.length?(typeof e[u])[0]:"";if(i>=r.length||"o"==(d=(typeof(s=r[i]))[0]))return!l||("u"==c?u>n&&!a:""==c!=a);if("u"==d){if(!l||"u"!=c)return!1}else if(l)if(c==d)if(u<=n){if(s!=e[u])return!1}else{if(a?s>e[u]:s<e[u])return!1;s!=e[u]&&(l=!1)}else if("s"!=c&&"n"!=c){if(a||u<=n)return!1;l=!1,u--}else{if(u<=n||d<c!=a)return!1;l=!1}else"s"!=c&&"n"!=c&&(l=!1,u--)}}var f=[],p=f.pop.bind(f);for(i=1;i<e.length;i++){var h=e[i];f.push(1==h?p()|p():2==h?p()&p():h?o(h,r):!p())}return!!p()};
const range = m[1845]();
process.stdout.write(JSON.stringify({
  chunk: j.u(996),
  low: o(range, "0.16.9"),
  min: o(range, "0.17.0"),
  cur: o(range, "0.26.3"),
  major: o(range, "1.0.0"),
}));
"""
        )
        out = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
        loaded = json.loads(out.stdout)
        chunk, = self.static.glob("996.*.js")
        digest = hashlib.sha256(chunk.read_bytes()).hexdigest()[:20]
        self.assertEqual(loaded.pop("chunk"), f"996.{digest}.js?v={digest}")
        self.assertEqual(chunk.name, f"996.{digest}.js")
        self.assertEqual(loaded, {"low": False, "min": True, "cur": True, "major": False})

    def test_fails_atomically_on_hash_drift(self):
        self.chunk.write_text("// changed upstream", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.extension.rglob("*") if p.is_file()}
        self.assertEqual(self.run_main(), 1)
        after = {p.name: p.read_bytes() for p in self.extension.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


class AcpClientWorkaroundsTest(unittest.IsolatedAsyncioTestCase):
    async def test_patch_keeps_per_event_details_at_debug_level(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td)
            (pkg / "default_acp_client.py").write_text(UPSTREAM_DEFAULT_ACP_CLIENT, encoding="utf-8")
            (pkg / "tool_call_manager.py").write_text(UPSTREAM_TOOL_CALL_MANAGER, encoding="utf-8")

            self.assertTrue(acp_patcher.patch_package(pkg))
            self.assertFalse(acp_patcher.patch_package(pkg))

            client_module = _load("default_acp_client", pkg / "default_acp_client.py")
            client = client_module.DefaultACPClient()
            manager = _load("tool_call_manager", pkg / "tool_call_manager.py").ToolCallManager()
            persona = client_module.persona = SimpleNamespace(log=logging.getLogger("persona"))
            event = SimpleNamespace(text="hello", tool_call_id="42", title="test", kind="read", status="done")
            with self.assertLogs(persona.log, level="DEBUG") as logs:
                client._handle_agent_message_chunk("s1", event)
                await client.session_update("s1", event)
                manager.handle_start("s1", event, persona)
                manager.handle_progress("s1", event, persona)
            self.assertEqual([record.levelname for record in logs.records], ["DEBUG"] * 4)
            for record, detail in zip(logs.records, ("5 chars", "session s1", "kind=read", "status=done")):
                self.assertIn(detail, record.getMessage())

    def test_fails_atomically_on_anchor_drift(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td)
            (pkg / "default_acp_client.py").write_text(UPSTREAM_DEFAULT_ACP_CLIENT, encoding="utf-8")
            (pkg / "tool_call_manager.py").write_text("# changed upstream\n", encoding="utf-8")

            with self.assertRaises(ValueError):
                acp_patcher.patch_package(pkg)
            self.assertEqual(
                (pkg / "default_acp_client.py").read_text(encoding="utf-8"),
                UPSTREAM_DEFAULT_ACP_CLIENT,
            )


class JupyterAiLockAlignmentTest(unittest.TestCase):
    def test_conda_locks_align_jupyter_ai_3_3_and_mcp_v1(self):
        for lock_name in ("linux-64.lock", "linux-aarch64.lock"):
            with self.subTest(lock_name):
                pkgs = _parse_conda_lock(JUPYTER_ENV / lock_name)
                self.assertEqual(pkgs.get("jupyter-ai"), "3.3.0")
                self.assertEqual(pkgs.get("jupyter-ai-core"), "3.3.0")
                self.assertEqual(pkgs.get("jupyter-ai-acp-client"), "0.4.0")
                self.assertEqual(pkgs.get("jupyter-ai-persona-manager"), "0.4.0")
                self.assertEqual(pkgs.get("jupyter-ai-router"), "0.1.2")
                self.assertEqual(pkgs.get("jupyter-ai-chat-commands"), "0.0.4")
                self.assertEqual(pkgs.get("jupyter-chat-components"), "0.7.0")
                self.assertTrue(
                    pkgs.get("jupyterlab-chat", "").startswith("0.26."),
                    pkgs.get("jupyterlab-chat"),
                )
                self.assertTrue(
                    pkgs.get("jupyterlab-commands-toolkit", "").startswith("0.3."),
                    pkgs.get("jupyterlab-commands-toolkit"),
                )
                mcp_ver = pkgs.get("mcp", "")
                self.assertTrue(re.match(r"^1\.\d+", mcp_ver), f"expected MCP 1.x for NBI compatibility, got {mcp_ver!r}")


if __name__ == "__main__":
    unittest.main()
