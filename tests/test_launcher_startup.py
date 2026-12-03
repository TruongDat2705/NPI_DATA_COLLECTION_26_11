import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
NATIVE_EXE = REPO_ROOT / "NPI Data Collection.exe"


class NativeDesktopLauncherTests(unittest.TestCase):
    def test_legacy_launcher_artifacts_removed(self):
        legacy_paths = [
            REPO_ROOT / "NPI_App.zip",
            REPO_ROOT / "NPI_URL.txt",
            REPO_ROOT / "launcher.py",
            REPO_ROOT / "Open_NPI_App.bat",
            REPO_ROOT / "Install_Desktop_Shortcut.bat",
            REPO_ROOT / "packaging" / "NPI Data Collection.spec",
            REPO_ROOT / "packaging" / "launcher-requirements.txt",
            REPO_ROOT / "packaging" / "build_launcher.bat",
            REPO_ROOT / "release" / "NPI_App",
            REPO_ROOT / "release" / "pyinstaller",
            REPO_ROOT / "release" / "build",
            REPO_ROOT / "release" / "NPI_Desktop_Shortcut",
            REPO_ROOT / "release" / "NPI_Desktop_Shortcut.zip",
            REPO_ROOT / "release" / "NPI_URL.txt",
        ]
        for path in legacy_paths:
            with self.subTest(path=str(path)):
                self.assertFalse(path.exists(), f"Legacy artifact still exists: {path}")

        self.assertTrue(NATIVE_EXE.is_file())
        self.assertTrue((REPO_ROOT / "packaging" / "desktop_launcher.cs").is_file())
        self.assertTrue((REPO_ROOT / "packaging" / "build_desktop_exe.bat").is_file())
        self.assertTrue((REPO_ROOT / "release" / "NPI Data Collection.exe").is_file())

    @unittest.skipUnless(os.name == "nt", "Native Windows desktop launcher EXE test requires Windows.")
    def test_native_exe_default_and_config_precedence(self):
        self.assertTrue(NATIVE_EXE.is_file())
        self.assertLess(NATIVE_EXE.stat().st_size, 50_000)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary_directory:
            root = Path(temporary_directory)
            desktop_sim = root / "desktop_sim"
            desktop_sim.mkdir()
            copied_exe = desktop_sim / "NPI Data Collection.exe"
            shutil.copy2(NATIVE_EXE, copied_exe)

            local_app_data = root / "localappdata"
            env = os.environ.copy()
            env["LOCALAPPDATA"] = str(local_app_data)

            # 1. Standalone copy uses baked default URL in default browser mode
            res_default = subprocess.run(
                [str(copied_exe), "--print-config"],
                cwd=str(desktop_sim),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(res_default.returncode, 0, msg=res_default.stderr or res_default.stdout)
            self.assertIn("URL=http://vnbh01ws0004:9172/login", res_default.stdout)
            self.assertIn("MODE=DEFAULT_BROWSER", res_default.stdout)

            # 2. %LOCALAPPDATA%\NPI Data Collection\NPI_URL.txt overrides default
            local_cfg = local_app_data / "NPI Data Collection" / "NPI_URL.txt"
            local_cfg.parent.mkdir(parents=True, exist_ok=True)
            local_cfg.write_text("http://10.240.31.112:9172\n", encoding="utf-8")
            res_local = subprocess.run(
                [str(copied_exe), "--print-config"],
                cwd=str(desktop_sim),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(res_local.returncode, 0, msg=res_local.stderr or res_local.stdout)
            self.assertIn("URL=http://10.240.31.112:9172/login", res_local.stdout)

            # 3. Adjacent NPI_URL.txt overrides %LOCALAPPDATA%
            (desktop_sim / "NPI_URL.txt").write_text("https://npi.corp.local:8443/\n", encoding="utf-8")
            res_adjacent = subprocess.run(
                [str(copied_exe), "--print-config"],
                cwd=str(desktop_sim),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(res_adjacent.returncode, 0, msg=res_adjacent.stderr or res_adjacent.stdout)
            self.assertIn("URL=https://npi.corp.local:8443/login", res_adjacent.stdout)

            # 4. --url CLI overrides adjacent NPI_URL.txt
            res_cli = subprocess.run(
                [str(copied_exe), "--url", "http://custom-host:9172", "--print-config"],
                cwd=str(desktop_sim),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(res_cli.returncode, 0, msg=res_cli.stderr or res_cli.stdout)
            self.assertIn("URL=http://custom-host:9172/login", res_cli.stdout)

    @unittest.skipUnless(os.name == "nt", "Native Windows desktop launcher EXE test requires Windows.")
    def test_native_exe_validates_and_rejects_malicious_urls(self):
        good_cases = [
            ("http://vnbh01ws0004:9172", "http://vnbh01ws0004:9172/login"),
            ("http://vnbh01ws0004:9172/", "http://vnbh01ws0004:9172/login"),
            ("http://vnbh01ws0004:9172/login", "http://vnbh01ws0004:9172/login"),
            ("https://npi-host:443", "https://npi-host:443/login"),
        ]
        for raw, expected in good_cases:
            with self.subTest(url=raw):
                res = subprocess.run(
                    [str(NATIVE_EXE), "--check-url", raw],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)
                self.assertEqual(res.stdout.strip(), expected)

        bad_payloads = [
            "file:///C:/Windows/win.ini",
            "ftp://10.0.0.1/data",
            "javascript:alert(1)",
            "http://",
            "http://user:pass@host:9172",
            "http://host:9172/a?x=1",
            "http://host:9172/a#frag",
            "http://host:9172\r\nX-Injected: 1",
            'http://host:9172/login" --gpu-launcher=calc',
            "http://host:9172/a&calc",
            "http://host:9172/a;calc",
            "http://host:9172/a|calc",
            "http://host:0",
            "http://host:99999",
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                res = subprocess.run(
                    [str(NATIVE_EXE), "--check-url", payload],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, msg=f"Payload unexpectedly accepted: {payload}")


if __name__ == "__main__":
    unittest.main()
