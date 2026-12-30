"""Exercise the release gate in a throwaway repository without network access."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/release-please.yml"


class WorkflowTests(unittest.TestCase):
    def test_publisher_identity_and_gates(self):
        workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
        triggers = workflow["on"]
        self.assertEqual(set(triggers), {"push", "workflow_dispatch"})
        self.assertEqual(triggers["push"], {"branches": ["main"], "tags": ["v*"]})
        self.assertEqual(triggers["workflow_dispatch"]["inputs"]["publish"]["default"], "false")
        jobs = workflow["jobs"]
        self.assertIn("refs/heads/main", jobs["release-please"]["if"])
        self.assertIn("outputs.fallback == 'true'", jobs["dispatch-tag"]["if"])
        self.assertIn("outputs.created == 'true'", jobs["dispatch-tag"]["if"])
        self.assertEqual(jobs["dispatch-tag"]["permissions"], {"actions": "write"})
        self.assertEqual(jobs["pypi"]["environment"], "pypi")
        self.assertEqual(jobs["pypi"]["permissions"], {"id-token": "write"})
        self.assertEqual(set(jobs["pypi"]["needs"]), {"validate", "publish", "distributions"})
        for name in ("publish", "pypi"):
            self.assertIn("startsWith(github.ref, 'refs/tags/v')", jobs[name]["if"])
            self.assertIn("needs.validate.outputs.verified == 'true'", jobs[name]["if"])
        for name, job in jobs.items():
            if name != "pypi":
                self.assertNotIn("id-token", job.get("permissions", {}))


@unittest.skipUnless(all(shutil.which(cmd) for cmd in ("bash", "git", "jq")), "requires bash, git and jq")
class TagGateTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "outputs"
        self.env = {
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.root),
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_REPOSITORY": "example/demo",
            "LATEST": "v1.2.3",
        }
        for name, script in {
            "gh": 'test "$*" = "api repos/example/demo/releases/latest --jq .tag_name" || exit 2\necho "$LATEST"',
            "sleep": "exit 0",
        }.items():
            command = self.root / name
            command.write_text("#!/bin/sh\n" + script + "\n")
            command.chmod(0o755)
        self.git("init", "--quiet", "-b", "main")
        (self.root / ".release-please-manifest.json").write_text(json.dumps({".": "1.2.3"}))
        self.git("add", ".release-please-manifest.json")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("tag", "v1.2.3")

    def commit(self):
        self.git("-c", "user.name=Example", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "-qm", "test: synthetic release")

    def verify(self, ref, success=False, **env):
        self.output.unlink(missing_ok=True)
        context = dict(self.env, GITHUB_REF=ref, GITHUB_REF_NAME=ref.split("/")[-1],
                       GITHUB_SHA=self.git("rev-parse", "HEAD"))
        result = subprocess.run(["bash", str(ROOT / "scripts/verify-release-tag.sh")],
                                cwd=self.root, env={**context, **env}, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if success:
            self.assertEqual(self.output.read_text().strip(), "verified=true")
        else:
            self.assertFalse(self.output.exists())

    def test_stable_tag_on_main(self):
        self.verify("refs/tags/v1.2.3", success=True)

    def test_branch_prerelease_and_version_mismatch(self):
        for ref in ("refs/heads/main", "refs/heads/v1.2.3", "refs/tags/v1.2.3rc1", "refs/tags/v1.2.4"):
            with self.subTest(ref=ref):
                self.verify(ref)

    def test_stale_release_or_wrong_commit(self):
        self.verify("refs/tags/v1.2.3", LATEST="v1.2.4")
        self.verify("refs/tags/v1.2.3", GITHUB_SHA="0" * 40)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.verify("refs/tags/v1.2.3")

    def test_tag_outside_main(self):
        self.commit()
        self.git("update-ref", "refs/tags/v1.2.3", "HEAD")
        self.verify("refs/tags/v1.2.3")
