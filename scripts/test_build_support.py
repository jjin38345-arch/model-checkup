import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sign_windows import sign_and_verify
from version_check import check_versions

ROOT = Path(__file__).resolve().parents[1]


class BuildSupportTests(unittest.TestCase):
    def test_current_versions_match(self):
        self.assertRegex(check_versions(ROOT), r"^\d+\.\d+\.\d+$")

    def test_version_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TEMP")) as directory:
            root = Path(directory)
            for folder in ("backend/app", "frontend"):
                (root / folder).mkdir(parents=True, exist_ok=True)
            (root / "backend/pyproject.toml").write_text('[project]\nversion="1.2.3"\n', encoding="utf-8")
            (root / "backend/app/main.py").write_text('APP_VERSION = "1.2.3"\n', encoding="utf-8")
            (root / "compose.yml").write_text('image: local/model-bench:9.9.9\n', encoding="utf-8")
            (root / "frontend/package.json").write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")
            (root / "frontend/package-lock.json").write_text(json.dumps({"version": "1.2.3", "packages": {"": {"version": "1.2.3"}}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "版本号不一致"):
                check_versions(root)

    def test_no_certificate_is_explicitly_unsigned(self):
        with patch.dict(os.environ, {"MODELCHECKUP_SIGN_THUMBPRINT": "", "MODELCHECKUP_SIGN_PFX": "", "MODELCHECKUP_SIGN_PASSWORD": ""}, clear=False):
            self.assertFalse(sign_and_verify(ROOT / "release" / "not-required.exe"))

    def test_thumbprint_signs_and_verifies(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TEMP")) as directory:
            executable = Path(directory) / "ModelCheckup.exe"
            executable.write_bytes(b"synthetic")
            calls = []
            with patch.dict(os.environ, {"MODELCHECKUP_SIGN_THUMBPRINT": "a" * 40, "MODELCHECKUP_SIGN_PFX": "", "MODELCHECKUP_SIGN_PASSWORD": ""}, clear=False), \
                 patch("sign_windows.find_signtool", return_value="signtool"), \
                 patch("sign_windows._run", side_effect=lambda arguments: calls.append(arguments) or ""):
                self.assertTrue(sign_and_verify(executable))
            self.assertEqual([call[1] for call in calls], ["sign", "verify"])
            self.assertIn("/sha1", calls[0])

    def test_pfx_or_password_is_rejected_before_signtool(self):
        secret = "synthetic-password-never-log"
        with patch.dict(os.environ, {"MODELCHECKUP_SIGN_THUMBPRINT": "", "MODELCHECKUP_SIGN_PFX": "certificate.pfx", "MODELCHECKUP_SIGN_PASSWORD": secret}, clear=False), \
             patch("sign_windows.subprocess.run", side_effect=AssertionError("must not be called")):
            with self.assertRaises(RuntimeError) as caught:
                sign_and_verify(ROOT / "release" / "not-required.exe")
        self.assertNotIn(secret, str(caught.exception))
        self.assertIn("Windows 证书库", str(caught.exception))

    def test_invalid_thumbprint_fails_before_signtool(self):
        with patch.dict(os.environ, {"MODELCHECKUP_SIGN_THUMBPRINT": "invalid", "MODELCHECKUP_SIGN_PFX": "", "MODELCHECKUP_SIGN_PASSWORD": ""}, clear=False), \
             patch("sign_windows.find_signtool", side_effect=AssertionError("must not be called")):
            with self.assertRaisesRegex(RuntimeError, "40 位"):
                sign_and_verify(ROOT / "release" / "not-required.exe")

    def test_build_inputs_have_expected_guards(self):
        build = (ROOT / "scripts/build_native.py").read_text(encoding="utf-8")
        command = (ROOT / "scripts/build_windows.cmd").read_bytes()
        status = (ROOT / "scripts/docker_status.sh").read_text(encoding="utf-8")
        upgrade = (ROOT / "scripts/upgrade_docker.sh").read_text(encoding="utf-8")
        self.assertIn('vitest", "run"', build)
        self.assertTrue(all(byte < 128 for byte in command), "build_windows.cmd must remain ASCII-only")
        self.assertNotIn("docker run", status)
        self.assertIn("umask 077", upgrade)
        self.assertIn('chmod 600 -- "$BACKUP_FILE"', upgrade)


if __name__ == "__main__":
    unittest.main(verbosity=2)