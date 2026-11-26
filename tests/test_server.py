import os
import unittest
from unittest.mock import patch

import app
import server


class ServerTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=False)
    @patch("server.serve")
    def test_runs_waitress_on_loopback_by_default(self, serve):
        os.environ.pop("HOST", None)
        os.environ.pop("PORT", None)
        os.environ.pop("NPI_SERVER_THREADS", None)
        os.environ.pop("NPI_ALLOW_INSECURE_LAN_HTTP", None)

        server.run_server()

        serve.assert_called_once_with(
            server.application,
            host="127.0.0.1",
            port=9172,
            threads=24,
            ident="NPI Data Collection",
        )

    @patch("server.serve")
    @patch.dict(os.environ, {"HOST": "10.240.53.133"}, clear=False)
    def test_rejects_private_bind_address_without_opt_in(self, serve):
        os.environ.pop("NPI_ALLOW_INSECURE_LAN_HTTP", None)
        with self.assertRaisesRegex(ValueError, "insecure LAN HTTP"):
            server.run_server()
        serve.assert_not_called()

    @patch("server.serve")
    @patch.dict(
        os.environ,
        {
            "HOST": "10.240.53.133",
            "NPI_ALLOW_INSECURE_LAN_HTTP": "1",
        },
        clear=False,
    )
    def test_allows_explicit_private_lan_bind(self, serve):
        server.run_server()
        serve.assert_called_once_with(
            server.application,
            host="10.240.53.133",
            port=9172,
            threads=24,
            ident="NPI Data Collection",
        )

    @patch("server.serve")
    @patch.dict(os.environ, {"NPI_SERVER_THREADS": "12"}, clear=False)
    def test_allows_thread_count_override(self, serve):
        os.environ.pop("HOST", None)
        os.environ.pop("PORT", None)
        os.environ.pop("NPI_ALLOW_INSECURE_LAN_HTTP", None)

        server.run_server()

        self.assertEqual(serve.call_args.kwargs["threads"], 12)

    @patch("server.serve")
    @patch.dict(
        os.environ,
        {
            "HOST": "0.0.0.0",
            "NPI_ALLOW_INSECURE_LAN_HTTP": "1",
        },
        clear=False,
    )
    def test_rejects_wildcard_bind_even_with_opt_in(self, serve):
        with self.assertRaisesRegex(ValueError, "private LAN IP"):
            server.run_server()
        serve.assert_not_called()

    @patch("server.serve")
    @patch.dict(
        os.environ,
        {
            "HOST": "8.8.8.8",
            "NPI_ALLOW_INSECURE_LAN_HTTP": "1",
        },
        clear=False,
    )
    def test_rejects_public_ip_bind_even_with_opt_in(self, serve):
        with self.assertRaisesRegex(ValueError, "private LAN IP"):
            server.run_server()
        serve.assert_not_called()

    @patch("app.ensure_account_deletion_schema")
    @patch("app.ensure_activity_schema")
    @patch("app.ensure_session_management_schema")
    def test_session_cookie_is_not_secure_only_in_explicit_lan_mode(
        self,
        _ensure_session_schema,
        _ensure_activity_schema,
        _ensure_account_deletion_schema,
    ):
        with patch.dict(os.environ, {"NPI_ALLOW_INSECURE_LAN_HTTP": "1"}):
            lan_app = app.create_app()
        self.assertFalse(lan_app.config["SESSION_COOKIE_SECURE"])

        with patch.dict(os.environ, {}, clear=True):
            local_app = app.create_app()
        self.assertTrue(local_app.config["SESSION_COOKIE_SECURE"])

    @patch("server.serve")
    @patch.dict(os.environ, {"NPI_SERVER_THREADS": "0"}, clear=False)
    def test_rejects_nonpositive_thread_count(self, serve):
        with self.assertRaisesRegex(ValueError, "at least 1"):
            server.run_server()
        serve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
