#!/usr/bin/env python3
"""Unit tests for .github/scripts/propose-coding-agents, on a scratch remote with a stand-in for gh."""
import itertools
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / ".github/scripts/propose-coding-agents"
BRANCH = "automation/coding-agents"
GH = """#!/bin/bash
echo "$1 $2" >> "${STATE}/calls"
case "$1 $2" in
    "pr list")
        [[ "$*" == *"--state open" || ! -e "${STATE}/failing" ]] || exit 1
        [[ "$*" == *"--state open" ]] || { cat "${STATE}/closed" 2>/dev/null || echo false; exit; }
        cat "${STATE}/open" 2>/dev/null || true
        ;;
    "pr view")
        [ ! -e "${STATE}/failing" ] || exit 1
        [ ! -e "${STATE}/late" ] || . "${STATE}/late"
        cat "${STATE}/approved" 2>/dev/null || echo false
        ;;
    "pr create") echo 7 > "${STATE}/open" ;;
esac
"""


class Propose(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.runs = itertools.count()
        (self.top / "gh").write_text(GH)
        (self.top / "gh").chmod(0o755)
        self.git("init", "--quiet", "--bare", "-b", "main", "remote.git", cwd=self.top)
        self.checkout = self.clone("setup")
        self.pin("1", "1")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "start")
        self.git("push", "--quiet", "origin", "main")

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", "-c", "user.name=github-actions[bot]",
             "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com", *args],
            cwd=cwd or self.checkout, check=True, capture_output=True, text=True).stdout

    def clone(self, name):
        self.git("clone", "--quiet", str(self.top / "remote.git"), name, cwd=self.top)
        return self.top / name

    def pin(self, agent, other):
        lines = [
            f'variable "CODEX_VERSION" {{ default = "{agent}" }}',
            *(f"# line {n}" for n in range(9)),
            f'variable "UBUNTU" {{ default = "{other}" }}',
            "",
        ]
        (self.checkout / "docker-bake.hcl").write_text("\n".join(lines))

    def propose(self, version, file="docker-bake.hcl", target='variable "CODEX_VERSION" { default = "1" }'):
        """Runs the script on a fresh checkout, with a change to `file`; its exit code and calls to gh."""
        self.checkout = self.clone(f"run-{next(self.runs)}")
        path = self.checkout / file
        if path.exists():
            replacement = target.replace('"1"', f'"{version}"')
            path.write_text(path.read_text().replace(target, replacement))
        else:
            path.write_text(version)
        self.git("add", "--intent-to-add", ".")
        update = self.checkout.with_suffix(".update")
        update.mkdir()
        (update / "agents.patch").write_text(self.git("diff", "--binary"))
        (update / "changes.txt").write_text(f"agent 1 -> {version}\n")
        self.git("reset", "--quiet", "--hard")
        (self.top / "calls").unlink(missing_ok=True)
        run = subprocess.run([SCRIPT, update], cwd=self.checkout, capture_output=True, text=True,
                             env={**os.environ, "PATH": f"{self.top}:{os.environ['PATH']}", "STATE": str(self.top)})
        calls = self.top / "calls"
        return run.returncode, calls.read_text().splitlines() if calls.exists() else []

    def proposed(self):
        return self.git("ls-remote", "origin", f"refs/heads/{BRANCH}").split()[:1]

    def test_opens_one_pull_request_and_refreshes_it(self):
        self.assertEqual(self.propose("2"), (0, ["pr list", "pr create"]))
        first = self.proposed()
        # The same change again, also after main moved elsewhere in the file.
        self.assertEqual(self.propose("2"), (0, ["pr list"]))
        self.checkout = self.clone("main")
        self.pin("1", "5")
        self.git("commit", "--quiet", "-am", "another")
        self.git("push", "--quiet", "origin", "main")
        self.assertEqual(self.propose("2"), (0, ["pr list"]))
        self.assertEqual(self.proposed(), first)
        self.assertEqual(self.propose("3"), (0, ["pr list", "pr view", "pr edit"]))
        self.assertNotEqual(self.proposed(), first)
        self.assertIn('variable "CODEX_VERSION" { default = "3" }', self.git("show", f"origin/{BRANCH}:docker-bake.hcl"))

    def test_leaves_an_approved_pull_request_alone(self):
        self.propose("2")
        first = self.proposed()
        (self.top / "approved").write_text("true")
        self.assertEqual(self.propose("3"), (0, ["pr list", "pr view"]))
        self.assertEqual(self.proposed(), first)

    def test_leaves_the_commits_of_others_alone(self):
        self.propose("2")
        self.git("commit", "--quiet", "--allow-empty", "-m", "fix")
        self.git("push", "--quiet", "origin", f"HEAD:{BRANCH}")
        theirs = self.proposed()
        self.assertEqual(self.propose("3"), (0, ["pr list"]))
        # Without its pull request nobody would see that updates have stopped.
        (self.top / "open").unlink()
        self.assertEqual(self.propose("3"), (1, ["pr list"]))
        self.assertEqual(self.proposed(), theirs)

    def test_leaves_an_edited_commit_alone(self):
        self.propose("2")
        self.pin("2", "edited")
        self.git("commit", "--quiet", "--amend", "--no-edit", "-a")
        self.git("push", "--quiet", "--force", "origin", f"HEAD:{BRANCH}")
        theirs = self.proposed()
        self.assertEqual(self.propose("3"), (0, ["pr list"]))
        self.assertEqual(self.proposed(), theirs)

    def test_leaves_a_reverted_change_alone(self):
        self.propose("2")
        self.git("revert", "--no-edit", "HEAD")
        self.git("push", "--quiet", "origin", f"HEAD:{BRANCH}")
        theirs = self.proposed()
        self.assertEqual(self.propose("3"), (0, ["pr list"]))
        self.assertEqual(self.proposed(), theirs)

    def test_a_declined_change_waits_for_a_newer_one(self):
        self.propose("2")
        (self.top / "open").unlink()
        # A pull request that never opened is not a declined one.
        self.assertEqual(self.propose("2"), (0, ["pr list", "pr list", "pr create"]))
        (self.top / "open").unlink()
        (self.top / "closed").write_text("true")
        self.assertEqual(self.propose("2"), (0, ["pr list", "pr list"]))
        # Also when the lines around it have changed since.
        self.checkout = self.clone("main")
        text = (self.checkout / "docker-bake.hcl").read_text()
        (self.checkout / "docker-bake.hcl").write_text(text.replace("# line 0", "# another line"))
        self.git("commit", "--quiet", "-am", "another")
        self.git("push", "--quiet", "origin", "main")
        self.assertEqual(self.propose("2"), (0, ["pr list", "pr list"]))
        (self.top / "failing").touch()
        self.assertEqual(self.propose("2"), (1, ["pr list", "pr list"]))
        (self.top / "failing").unlink()
        self.assertEqual(self.propose("3"), (0, ["pr list", "pr create"]))

    def test_a_commit_that_arrives_during_the_run_stays(self):
        self.propose("2")
        self.git("commit", "--quiet", "--allow-empty", "-m", "fix")
        theirs = self.git("rev-parse", "HEAD").split()
        (self.top / "late").write_text(f"git -C {self.checkout} push --quiet origin HEAD:{BRANCH}\n")
        code, calls = self.propose("3")
        self.assertNotEqual(code, 0)
        self.assertNotIn("pr edit", calls)
        self.assertEqual(self.proposed(), theirs)

    def test_an_unanswered_approval_question_stops_the_run(self):
        self.propose("2")
        first = self.proposed()
        (self.top / "failing").touch()
        self.assertNotEqual(self.propose("3")[0], 0)
        self.assertEqual(self.proposed(), first)

    def test_refuses_any_other_file(self):
        self.assertEqual(self.propose("x", file="other.sh"), (1, []))
        self.assertEqual(self.proposed(), [])

    def test_refuses_non_agent_bake_variable(self):
        self.assertEqual(
            self.propose("99.99", target='variable "UBUNTU" { default = "1" }'),
            (1, []),
        )
        self.assertEqual(self.proposed(), [])


if __name__ == "__main__":
    unittest.main()
