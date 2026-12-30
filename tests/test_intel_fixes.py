import os
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from patch_intel_build import FIXES, patch


class IntelFixTests(unittest.TestCase):
    def test_pinned_fixes_apply_once(self):
        for name, (pin, snippet) in FIXES.items():
            recipe = f"class Test < Formula\n{pin}\n  def install\n  end\nend\n"
            updated = patch(name, recipe)
            self.assertIn(snippet, updated)
            self.assertEqual(patch(name, updated), updated)
            future = recipe.replace(pin, '  version "future"')
            self.assertEqual(patch(name, future), future)
            with self.assertRaises(ValueError):
                patch(name, pin)

    def test_aws_preparation_is_inert_outside_hosted_intel(self):
        for kind, arch in (("self-hosted", "X64"), ("github-hosted", "ARM64")):
            env = dict(os.environ, GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT=kind,
                       RUNNER_ARCH=arch, RUNNER_OS="macOS", RUNNER_TEMP="/no-such-directory")
            subprocess.run(["bash", SCRIPTS / "prepare_awscli.sh"], check=True, env=env)
