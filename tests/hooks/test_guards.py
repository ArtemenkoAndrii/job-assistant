"""Tests for the Claude Code guard hooks in .claude/hooks/.

Fake secrets are assembled at run time so that this file itself never contains one
(gitleaks scans the repo).
"""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".claude" / "hooks"
sys.path.insert(0, str(HOOKS))

import guard_bash  # noqa: E402
import guard_read  # noqa: E402
import guard_status  # noqa: E402
import guard_write  # noqa: E402


def fake(prefix, body_len, alphabet="a1B2c3D4e5"):
    return prefix + (alphabet * (body_len // len(alphabet) + 1))[:body_len]


class GuardBash(unittest.TestCase):
    def blocked(self, cmd, branch="13-ci-guardrails"):
        return guard_bash.check(cmd, branch=branch) is not None

    def test_blocks_push_to_main(self):
        for cmd in ["git push origin main", "git push origin HEAD:main",
                    "git push -u origin main", "git push origin refs/heads/main",
                    "cd x && git push origin main"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.blocked(cmd))

    def test_blocks_bare_push_on_main(self):
        self.assertTrue(self.blocked("git push", branch="main"))

    def test_blocks_force_push(self):
        for cmd in ["git push --force origin 13-x", "git push -f",
                    "git push --force-with-lease", "git push origin +13-x"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.blocked(cmd))

    def test_blocks_bypasses(self):
        for cmd in ["git commit --no-verify -m x", "git config core.hooksPath /dev/null",
                    "gh repo delete ArtemenkoAndrii/job-assistant", "gh repo edit --visibility private",
                    "gh api repos/o/r/rulesets/1 -X PUT", "gh api -X DELETE repos/o/r/issues/1",
                    "gh auth token", "gh auth status --show-token", "gh auth status -t", "cat ~/.config/gh/hosts.yml", "cat ~/.config/*/hosts.yml", "cat .env", "cat ./.env.local", "source .env",
                    "ls config/secrets/"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.blocked(cmd))

    def test_allows_normal_work(self):
        for cmd in ["git push -u origin 13-ci-guardrails", "git push origin 12-fix-main-page",
                    "git push origin main-docs", "git merge main", "git pull origin main",
                    "git commit -m 'fix -f flag docs'", "git push --follow-tags",
                    "cp .env.example /tmp/x", "gh pr create", "gh api repos/o/r/pulls", "gh issue view 14", "gh auth status", "ls ~/.config/gh-dash",
                    "node -e 'console.log(process.env.HOME)'", "scripts/lint.sh"]:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.blocked(cmd))

    def test_hook_protocol(self):
        payload = json.dumps({"tool_name": "Bash", "cwd": str(ROOT),
                              "tool_input": {"command": "git push origin main"}})
        out = subprocess.run([sys.executable, str(HOOKS / "guard_bash.py")], input=payload,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("ADR-0003", out.stderr)


class GuardRead(unittest.TestCase):
    def test_blocks_gh_config(self):
        for tool_input in [{"file_path": "/home/node/.config/gh/hosts.yml"},
                           {"pattern": "oauth_token", "path": "/home/node/.config/gh"},
                           {"pattern": "~/.config/gh/*"},
                           {"file_path": "~/.config/./gh/hosts.yml"},
                           {"pattern": "hosts.yml", "path": "~"},
                           {"pattern": "gh/*", "path": "~/.config"},
                           {"pattern": "token", "path": "/"}]:
            with self.subTest(tool_input=tool_input):
                self.assertIsNotNone(guard_read.check(tool_input))

    def test_allows_repo_files(self):
        for tool_input in [{"file_path": "docs/dev-environment.md"}, {"pattern": "gh api", "path": "."},
                           {"pattern": "**/*.py"}, {"file_path": "/home/node/.config/gh-dash/config.yml"}]:
            with self.subTest(tool_input=tool_input):
                self.assertIsNone(guard_read.check(tool_input))


class GuardWrite(unittest.TestCase):
    def blocked(self, tool_input):
        return guard_write.check(tool_input) is not None

    def test_blocks_secret_files(self):
        for path in [".env", "app/.env.production", "infra/secrets/db.txt", "certs/server.pem",
                     "C:\\repo\\.env"]:
            with self.subTest(path=path):
                self.assertTrue(self.blocked({"file_path": path, "content": "x"}))

    def test_allows_env_example(self):
        self.assertFalse(self.blocked({"file_path": ".env.example", "content": "OPENAI_API_KEY="}))

    def test_blocks_secrets_in_content(self):
        secrets = [
            fake("gh" + "p_", 36),
            fake("github" + "_pat_", 60),
            fake("sk-" + "ant-api03-", 40),
            fake("sk-" + "proj-", 48),
            "AK" + "IA" + "ABCDEFGHIJKLMNOP",
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            "CF-Access-Client-" + "Secret: " + "0123456789abcdef" * 4,
        ]
        for secret in secrets:
            with self.subTest(secret=secret[:12]):
                self.assertTrue(self.blocked({"file_path": "notes.md", "content": f"x {secret} y"}))

    def test_checks_edit_and_multiedit(self):
        token = fake("gh" + "p_", 36)
        self.assertTrue(self.blocked({"file_path": "a.py", "old_string": "a", "new_string": token}))
        self.assertTrue(self.blocked({"file_path": "a.py",
                                      "edits": [{"old_string": "a", "new_string": "b"},
                                                {"old_string": "c", "new_string": token}]}))

    def test_allows_placeholders(self):
        for text in ["OPENAI_API_KEY=${OPENAI_API_KEY}", "CF-Access-Client-Secret: <from secret manager>",
                     "sk-...", "token: ghp_xxx"]:
            with self.subTest(text=text):
                self.assertFalse(self.blocked({"file_path": "docs/x.md", "content": text}))

    def test_hook_protocol(self):
        payload = json.dumps({"tool_name": "Write",
                              "tool_input": {"file_path": ".env", "content": "A=1"}})
        out = subprocess.run([sys.executable, str(HOOKS / "guard_write.py")], input=payload,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)


def doc(status, body="Body text."):
    return f"# Spec: X\n\n| | |\n|---|---|\n| **Issue** | #1 |\n| **Status** | {status} |\n\n{body}\n"


class GuardStatus(unittest.TestCase):
    """Only the owner sets Accepted, Approved or Rejected on intent, spec and plan (#96)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name) / "docs" / "changes" / "1-x"
        self.dir.mkdir(parents=True)

    def path(self, name="spec.md", status=None):
        p = self.dir / name
        if status is not None:
            p.write_text(doc(status), encoding="utf-8")
        return str(p)

    def blocked(self, tool_input):
        return guard_write.check(tool_input) is not None

    def test_blocks_setting_owner_status(self):
        for name, value in [("intent.md", "Accepted"), ("spec.md", "Accepted"),
                            ("plan.md", "Approved"), ("intent.md", "Rejected")]:
            with self.subTest(name=name, value=value):
                path = self.path(name, "Draft")
                self.assertTrue(self.blocked({"file_path": path, "content": doc(value)}))
                self.assertTrue(self.blocked({"file_path": path, "old_string": "| Draft |",
                                              "new_string": f"| {value} (owner answers) |"}))
                self.assertTrue(self.blocked({"file_path": path, "edits": [
                    {"old_string": "Body text.", "new_string": "New body."},
                    {"old_string": "| Draft |", "new_string": f"| {value} |"}]}))

    def test_blocks_new_doc_created_accepted(self):
        self.assertTrue(self.blocked({"file_path": self.path("intent.md"),
                                      "content": doc("Accepted")}))

    def test_allows_draft_done_and_edits_of_accepted_docs(self):
        self.assertFalse(self.blocked({"file_path": self.path("intent.md"), "content": doc("Draft")}))
        plan = self.path("plan.md", "Approved")
        self.assertFalse(self.blocked({"file_path": plan, "old_string": "| Approved |",
                                       "new_string": "| Done |"}))
        spec = self.path("spec.md", "Accepted")
        self.assertFalse(self.blocked({"file_path": spec, "old_string": "Body text.",
                                       "new_string": "Divergence log updated."}))
        self.assertFalse(self.blocked({"file_path": spec, "content": doc("Accepted", "Rewritten.")}))
        self.assertFalse(self.blocked({"file_path": spec, "old_string": "| Accepted |",
                                       "new_string": "| Draft |"}))

    def test_ignores_other_files(self):
        for path in ["docs/templates/spec.md", "docs/adr/0014-x.md", "README.md",
                     "docs/changes/README.md"]:
            with self.subTest(path=path):
                self.assertFalse(self.blocked({"file_path": path, "content": doc("Accepted")}))

    def test_bash(self):
        for cmd in ["sed -i 's/Draft/Accepted/' docs/changes/26-x/spec.md",
                    "perl -pi -e 's/Draft/Approved/' docs/changes/26-x/plan.md",
                    "echo '| **Status** | Accepted |' > docs/changes/26-x/intent.md",
                    "python3 -c \"open('intent.md','w').write('Accepted')\""]:
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(guard_bash.check(cmd, branch="1-x"))
        for cmd in ["grep Accepted docs/changes/*/spec.md", "git log -- docs/changes/26-x/plan.md",
                    "sed -i 's/foo/bar/' docs/changes/26-x/spec.md",
                    "git commit -m 'Spec: owner answers'"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(guard_bash.check(cmd, branch="1-x"))

    def test_status_parsing(self):
        self.assertEqual(guard_status.status(doc("Accepted (owner, 2026-12-02)")), "Accepted")
        self.assertIsNone(guard_status.status("no table"))

    def test_hook_protocol(self):
        payload = json.dumps({"tool_name": "Write", "tool_input": {
            "file_path": self.path("spec.md", "Draft"), "content": doc("Accepted")}})
        out = subprocess.run([sys.executable, str(HOOKS / "guard_write.py")], input=payload,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("only the owner accepts", out.stderr)


if __name__ == "__main__":
    unittest.main()
