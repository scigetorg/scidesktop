#!/usr/bin/env python3
"""Unit tests for .github/scripts/select-pr-images."""
import importlib.machinery
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "select-pr-images"

loader = importlib.machinery.SourceFileLoader("select_pr_images", str(SCRIPT))
spec = importlib.util.spec_from_loader("select_pr_images", loader)
assert spec is not None
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)


class SelectPrImagesTests(unittest.TestCase):
    def test_single_domain_image_scopes_to_base_and_domain(self):
        self.assertEqual(
            mod.select_images(["images/omopdesktop/Dockerfile"], ROOT),
            "scidesktop omopdesktop",
        )

    def test_domain_exclusive_component_scopes_to_owning_domain(self):
        self.assertEqual(
            mod.select_images(["components/omop-env/environment.yml"], ROOT),
            "scidesktop omopdesktop",
        )

    def test_shared_domain_component_selects_all_owning_domains(self):
        result = mod.select_images(["components/jupyterlab-tabular-viewer/Dockerfile"], ROOT)
        self.assertEqual(result, "scidesktop datadesktop omopdesktop")

    def test_base_image_or_base_component_falls_back_to_all(self):
        self.assertEqual(mod.select_images(["images/scidesktop/Dockerfile"], ROOT), "all")
        self.assertEqual(mod.select_images(["components/jupyter-env/Dockerfile"], ROOT), "all")

    def test_shared_infra_and_workflow_files_fall_back_to_all(self):
        for path in ("docker-bake.hcl", "test/contract.py", ".github/workflows/image.yml", "deploy/apparmor-scidesktop"):
            self.assertEqual(mod.select_images([path], ROOT), "all", path)

    def test_empty_or_docs_only_fails_open_to_all(self):
        self.assertEqual(mod.select_images([], ROOT), "all")
        self.assertEqual(mod.select_images(["README.md"], ROOT), "all")

    def test_domain_plus_docs_stays_scoped(self):
        self.assertEqual(
            mod.select_images(["docs/images.md", "images/genomicsdesktop/Dockerfile"], ROOT),
            "scidesktop genomicsdesktop",
        )

    def test_git_changed_files_reports_both_paths_on_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git = lambda *args: subprocess.run(
                ["git", *args], cwd=repo, check=True, capture_output=True, text=True
            )
            git("init")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.com")
            src = repo / "images" / "omopdesktop" / "notes.txt"
            src.parent.mkdir(parents=True)
            src.write_text("shared content for rename detection\n" * 20, encoding="utf-8")
            git("add", ".")
            git("commit", "-m", "init")
            base = git("rev-parse", "HEAD").stdout.strip()

            dst = repo / "docs" / "notes.txt"
            dst.parent.mkdir(parents=True)
            git("mv", "images/omopdesktop/notes.txt", "docs/notes.txt")
            git("commit", "-m", "rename to docs")
            head = git("rev-parse", "HEAD").stdout.strip()

            changed = mod.git_changed_files(repo, base, head)
            self.assertEqual(sorted(changed), ["docs/notes.txt", "images/omopdesktop/notes.txt"])
            self.assertEqual(mod.select_images(changed, ROOT), "scidesktop omopdesktop")


if __name__ == "__main__":
    unittest.main()
