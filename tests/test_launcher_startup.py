import ast
import unittest
import tempfile
from unittest.mock import Mock, patch
from pathlib import Path

import launcher


class LauncherStartupTests(unittest.TestCase):
    def test_allows_remote_http_url(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            config = Path(temporary_directory) / "NPI_URL.txt"
            config.write_text("http://npi-host:9172", encoding="utf-8")
            with patch(
                "launcher.application_directory",
                return_value=Path(temporary_directory),
            ):
                self.assertEqual(
                    launcher.application_url(),
                    "http://npi-host:9172",
                )

    def test_allows_http_and_https_urls(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            config = Path(temporary_directory) / "NPI_URL.txt"
            with patch(
                "launcher.application_directory",
                return_value=Path(temporary_directory),
            ):
                for url in (
                    "https://npi-host:443",
                    "http://10.240.53.133:9172",
                    "http://127.0.0.1:9172",
                ):
                    with self.subTest(url=url):
                        config.write_text(url, encoding="utf-8")
                        self.assertEqual(launcher.application_url(), url)

    def test_login_url_uses_login_route_without_duplication(self):
        self.assertEqual(
            launcher.login_url("http://127.0.0.1:9172"),
            "http://127.0.0.1:9172/login",
        )
        self.assertEqual(
            launcher.login_url("http://127.0.0.1:9172/"),
            "http://127.0.0.1:9172/login",
        )
        self.assertEqual(
            launcher.login_url("http://127.0.0.1:9172/login"),
            "http://127.0.0.1:9172/login",
        )

    def test_detects_local_hostname_as_server_host(self):
        with patch("launcher.socket.gethostname", return_value="npi-host"):
            self.assertTrue(
                launcher.should_start_local_server(
                    "http://npi-host:9172"
                )
            )

    @patch(
        "launcher.local_ip_addresses",
        return_value={"192.168.1.20"},
    )
    @patch(
        "launcher.socket.getaddrinfo",
        return_value=[(None, None, None, None, ("192.168.1.20", 0))],
    )
    def test_detects_local_dns_alias_as_server_host(
        self,
        _getaddrinfo,
        _local_addresses,
    ):
        self.assertTrue(
            launcher.should_start_local_server(
                "http://npi-alias:9172"
            )
        )

    def test_does_not_start_local_server_for_remote_host(self):
        with patch("launcher.socket.gethostname", return_value="npi-host"), \
             patch("launcher.socket.getfqdn", return_value="npi-host.local"), \
             patch("launcher.socket.getaddrinfo", side_effect=OSError), \
             patch("launcher.local_ip_addresses", return_value=set()):
            self.assertFalse(
                launcher.should_start_local_server(
                    "http://remote-host:9172"
                )
            )

    def test_main_starts_server_when_local_host_is_unavailable(self):
        process = Mock()
        with patch(
            "launcher.application_url",
            return_value="http://npi-host:9172",
        ), patch(
            "launcher.should_start_local_server",
            return_value=True,
        ), patch(
            "launcher.local_server_is_available",
            return_value=False,
        ), patch(
            "launcher.start_local_server",
            return_value=process,
        ) as start_server, patch(
            "launcher.wait_for_local_server",
        ) as wait_for_server, patch(
            "launcher._probe_http_url",
            return_value=200,
        ) as probe_http_url, patch(
            "launcher.ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID",
        ), patch(
            "launcher.open_desktop_window",
        ) as open_window:
            launcher.main()

        probe_http_url.assert_called_once_with("http://npi-host:9172", timeout=8)

        start_server.assert_called_once_with()
        wait_for_server.assert_called_once_with(
            "http://npi-host:9172",
            process,
        )
        open_window.assert_called_once_with("http://npi-host:9172")

    @patch("launcher.webview.start")
    @patch("launcher.webview.create_window")
    @patch(
        "launcher.application_resource_path",
        return_value=launcher.Path("bundle") / "npi_app.ico",
    )
    def test_opens_desktop_window_with_edge_webview2(
        self,
        _resource_path,
        create_window,
        start,
    ):
        launcher.open_desktop_window("http://127.0.0.1:9172")

        create_window.assert_called_once_with(
            "NPI Data Collection System",
            "http://127.0.0.1:9172/login",
            width=1280,
            height=820,
            min_size=(900, 600),
            text_select=True,
            confirm_close=True,
        )
        start.assert_called_once_with(
            gui="edgechromium",
            icon=str(launcher.Path("bundle") / "npi_app.ico"),
        )

    @patch("launcher.time.sleep")
    @patch("launcher.local_server_is_available", side_effect=[False, False, True])
    def test_waits_until_server_login_is_ready(self, is_available, sleep):
        process = Mock()
        process.poll.return_value = None

        launcher.wait_for_local_server("http://127.0.0.1:9172", process)

        self.assertEqual(is_available.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(
            launcher.SERVER_STARTUP_POLL_INTERVAL_SECONDS
        )

    @patch("launcher.time.sleep")
    @patch("launcher.local_server_is_available", return_value=False)
    def test_fails_early_if_server_process_exits(
        self,
        _is_available,
        _sleep,
    ):
        process = Mock()
        process.poll.return_value = 1

        with self.assertRaisesRegex(RuntimeError, "exit code 1"):
            launcher.wait_for_local_server(
                "http://127.0.0.1:9172",
                process,
            )

    def test_launcher_does_not_import_tkinter(self):
        tree = ast.parse(Path(launcher.__file__).read_text(encoding="utf-8"))
        imported_roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
        self.assertNotIn("tkinter", imported_roots)

    def test_show_error_uses_win32_messagebox_on_windows(self):
        with patch("launcher.os.name", "nt"), \
             patch("launcher.ctypes.windll.user32.MessageBoxW") as message_box:
            launcher.show_error("Connection failed")

        message_box.assert_called_once_with(
            0,
            "Connection failed",
            "NPI Data Collection System",
            0x10,
        )

    def test_application_resource_path_prefers_meipass_then_falls_back(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            meipass_dir = root / "_internal"
            app_dir = root / "app"
            meipass_dir.mkdir()
            app_dir.mkdir()
            bundled_icon = meipass_dir / "npi_app.ico"
            bundled_icon.write_bytes(b"ico")
            fallback_icon = app_dir / "fallback.ico"
            fallback_icon.write_bytes(b"ico")

            with patch.object(launcher.sys, "_MEIPASS", str(meipass_dir), create=True), \
                 patch("launcher.application_directory", return_value=app_dir):
                self.assertEqual(
                    launcher.application_resource_path("npi_app.ico"),
                    bundled_icon,
                )
                self.assertEqual(
                    launcher.application_resource_path("fallback.ico"),
                    fallback_icon,
                )


if __name__ == "__main__":
    unittest.main()
