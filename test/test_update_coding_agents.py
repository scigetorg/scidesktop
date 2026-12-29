#!/usr/bin/env python3
"""Unit tests for .github/scripts/update-coding-agents, without a network."""
import base64
import contextlib
import hashlib
from importlib.machinery import SourceFileLoader
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / ".github/scripts/update-coding-agents"
loader = SourceFileLoader("update_coding_agents", str(SCRIPT))
script = importlib.util.module_from_spec(importlib.util.spec_from_loader("update_coding_agents", loader))
loader.exec_module(script)
OLD, NEW = "a" * 64, "b" * 64
CHECKSUMS = ("CLAUDE_CODE_SHA256", "CODEX_SHA256", "CODEX_CODE_MODE_HOST_SHA256", "OPENCODE_SHA256",
             "ANTIGRAVITY_ACP_SHA256")
VERSIONS = {"CLAUDE_CODE_VERSION": "2.1.9", "CODEX_VERSION": "0.9.0", "OPENCODE_VERSION": "2.0.0",
            "ANTIGRAVITY_ACP_VERSION": "1.0.0-1"}


class Update(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        script.BAKE = Path(folder.name, "docker-bake.hcl")
        script.ADAPTERS = Path(folder.name, "package.json")
        pins = {**VERSIONS, **{f"{name}_{arch}": OLD for name in CHECKSUMS for arch in ("AMD64", "ARM64")}}
        script.BAKE.write_text("".join(f'variable "{k}" {{ default = "{v}" }}\n' for k, v in pins.items()))
        script.ADAPTERS.write_text(json.dumps({"dependencies": {
            "@agentclientprotocol/claude-agent-acp": "0.1.0", "@agentclientprotocol/codex-acp": "2.0.0"}}))
        self.locks = 0
        script.lock = self.lock
        script.fetch = self.fetch
        script.codex_versions = lambda accepted: {"^0.10.0": ["0.10.0", "0.10.2", "0.10.3-alpha.1"]}[accepted]

        npm, archive = script.NPM, b"archive"
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()
        google = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.1.0-7/linux-{}/cli_linux_{}.tar.gz"
        self.web = {
            f"{script.CLAUDE}/stable": b"2.1.10\n",
            f"{script.CLAUDE}/2.1.10/manifest.json": {"platforms": {
                "linux-x64": {"checksum": NEW}, "linux-arm64": {"checksum": NEW}}},
            f"{npm}/@agentclientprotocol/claude-agent-acp": {"versions": {
                version: {"dependencies": {"@anthropic-ai/claude-agent-sdk": sdk}}
                for version, sdk in (("0.2.0", "0.3.9"), ("0.10.0", "0.3.10"), ("0.11.0", "0.3.11"))}},
            **{f"{npm}/@anthropic-ai/claude-agent-sdk/0.3.{n}": {"claudeCodeVersion": f"2.1.{n}"} for n in (9, 10, 11)},
            f"{npm}/@agentclientprotocol/codex-acp/latest": {"version": "2.1.0"},
            f"{npm}/@agentclientprotocol/codex-acp/2.1.0": {"dependencies": {"@openai/codex": "^0.10.0"}},
            "https://api.github.com/repos/openai/codex/releases/tags/rust-v0.10.2": {"assets": [
                {"name": f"{program}-{machine}-unknown-linux-musl.tar.gz", "digest": f"sha256:{NEW}"}
                for program in ("codex", "codex-code-mode-host") for machine in ("x86_64", "aarch64")]},
            f"{npm}/@opencode/cli/latest": {"version": "2.0.1"},
        }
        for node, arch, folder_name in (("x64", "amd64", "x64"), ("arm64", "arm64", "arm")):
            url = google.format(folder_name, node)
            self.web[f"{npm}/@opencode/cli-linux-{node}/2.0.1"] = {
                "dist": {"tarball": f"https://example.org/{node}.tgz", "integrity": integrity}}
            self.web[f"https://example.org/{node}.tgz"] = self.web[url] = archive
            self.web[f"{script.AGY}/linux_{arch}.json"] = {
                "version": "1.1.0", "url": url, "sha512": hashlib.sha512(archive).hexdigest()}

    def lock(self):
        self.locks += 1

    def fetch(self, url):
        body = self.web[url]
        return body if isinstance(body, bytes) else json.dumps(body).encode()

    def update(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            script.main()
        return printed.getvalue().splitlines()

    def assert_refused(self, reason):
        before = script.BAKE.read_text(), script.ADAPTERS.read_text()
        with self.assertRaisesRegex(SystemExit, reason):
            self.update()
        self.assertEqual((script.BAKE.read_text(), script.ADAPTERS.read_text()), before)

    def test_pins_every_agent_and_then_changes_nothing(self):
        self.assertEqual(self.update(), [
            "Claude Code 2.1.9 -> 2.1.10",
            "claude-agent-acp 0.1.0 -> 0.10.0",    # 0.11.0 is made for a newer Claude Code
            "codex-acp 2.0.0 -> 2.1.0",
            "Codex 0.9.0 -> 0.10.2",
            "OpenCode 2.0.0 -> 2.0.1",
            "Antigravity 1.0.0-1 -> 1.1.0-7"])
        text = script.BAKE.read_text()
        self.assertNotIn(OLD, text)
        self.assertEqual(text.count(hashlib.sha256(b"archive").hexdigest()), 4)
        self.assertEqual(self.locks, 1)
        self.assertEqual(self.update(), [])
        self.assertEqual((script.BAKE.read_text(), self.locks), (text, 1))

    def test_a_version_never_goes_down(self):
        self.web[f"{script.CLAUDE}/stable"] = b"2.1.8"
        self.web[f"{script.CLAUDE}/2.1.8/manifest.json"] = self.web[f"{script.CLAUDE}/2.1.10/manifest.json"]
        self.assertFalse([change for change in self.update() if change.startswith("Claude Code")])

    def test_another_build_of_a_pinned_release_is_left_out(self):
        self.update()
        before = script.BAKE.read_text()
        for arch in ("amd64", "arm64"):
            manifest = self.web[f"{script.AGY}/linux_{arch}.json"]
            manifest["url"] = manifest["url"].replace("1.1.0-7", "1.1.0-6")
            manifest["sha512"] = hashlib.sha512(b"another").hexdigest()
            self.web[manifest["url"]] = b"another"
        self.assertEqual(self.update(), [])
        self.assertEqual(script.BAKE.read_text(), before)

    def test_a_corrupt_archive_is_refused(self):
        self.web["https://example.org/arm64.tgz"] = b"corrupt"
        self.assert_refused("sha512 mismatch")

    def test_a_version_published_again_is_refused(self):
        self.update()
        self.web[f"{script.CLAUDE}/2.1.10/manifest.json"]["platforms"]["linux-x64"]["checksum"] = "c" * 64
        self.assert_refused("published again")

    def test_architectures_at_different_releases_are_refused(self):
        manifest = self.web[f"{script.AGY}/linux_arm64.json"]
        self.web[manifest["url"].replace("1.1.0-7", "1.1.0-8")] = b"archive"
        manifest["url"] = manifest["url"].replace("1.1.0-7", "1.1.0-8")
        self.assert_refused("different releases")

    def test_an_archive_from_elsewhere_is_refused(self):
        self.web[f"{script.AGY}/linux_amd64.json"]["url"] = "https://example.org/x64.tgz"
        self.assert_refused("unexpected Antigravity archive")


if __name__ == "__main__":
    unittest.main()
