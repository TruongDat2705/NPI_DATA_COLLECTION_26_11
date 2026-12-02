import os
import time
import unittest
from unittest.mock import patch

from multiprocessing.connection import AuthenticationError, Client

from src.host_control import ControlServer, request_control


class HostControlTests(unittest.TestCase):
    def test_real_check_survives_response_slower_than_old_api_deadline(self):
        def slow_check(message):
            time.sleep(11)
            return {"packages": []}

        server = ControlServer(slow_check).start()
        try:
            with patch.dict(os.environ, NPI_CONTROL_PIPE=server.address,
                            NPI_CONTROL_KEY=server.key):
                self.assertEqual(request_control({"operation": "check"}, timeout=10),
                                 {"packages": []})
        finally:
            server.close()

    def test_check_budget_exceeds_share_deadline_without_slowing_other_operations(self):
        with patch("src.host_control.request_at", return_value={}) as send:
            request_control({"operation": "check"}, timeout=10)
            self.assertEqual(send.call_args.args[-1], 70)
            request_control({"operation": "check", "includeSupervisor": True}, timeout=10)
            self.assertEqual(send.call_args.args[-1], 70)
            request_control({"operation": "status"}, timeout=2)
            self.assertEqual(send.call_args.args[-1], 2)

    def test_control_rejects_non_object_messages(self):
        with self.assertRaises(ValueError):
            request_control(None)

    def test_authenticated_round_trip_and_handler_error(self):
        def handler(message):
            if message.get("operation") == "status":
                return {"available": True}
            raise ValueError("Invalid operation")

        server = ControlServer(handler)
        server.start()
        try:
            with patch.dict(os.environ, NPI_CONTROL_PIPE=server.address,
                            NPI_CONTROL_KEY=server.key):
                self.assertEqual(request_control({"operation": "status"}),
                                 {"available": True})
                with self.assertRaisesRegex(ValueError, "Invalid operation"):
                    request_control({"operation": "other"})
        finally:
            server.close()

    def test_wrong_key_and_oversized_request_rejected(self):
        server = ControlServer(lambda message: message)
        server.start()
        try:
            with patch.dict(os.environ, NPI_CONTROL_PIPE=server.address,
                            NPI_CONTROL_KEY="00" * 32):
                with self.assertRaises((AuthenticationError, EOFError, OSError)):
                    request_control({"operation": "status"}, timeout=2)
            with patch.dict(os.environ, NPI_CONTROL_PIPE=server.address,
                            NPI_CONTROL_KEY=server.key):
                with self.assertRaises(ValueError):
                    request_control({"payload": "x" * 100000})
        finally:
            server.close()

    def test_idle_unauthenticated_client_does_not_block_authenticated_client(self):
        server = ControlServer(lambda message: {"ok": True})
        server.start()
        try:
            family = "AF_PIPE" if os.name == "nt" else "AF_UNIX"
            with Client(server.address, family=family):
                with patch.dict(os.environ, NPI_CONTROL_PIPE=server.address,
                                NPI_CONTROL_KEY=server.key):
                    self.assertEqual(request_control({"operation": "status"}, timeout=2),
                                     {"ok": True})
        finally:
            server.close()

    @unittest.skipUnless(os.name == "nt", "Windows named-pipe ACL")
    def test_pipe_acl_grants_only_current_user(self):
        import ctypes
        from ctypes import wintypes

        server = ControlServer(lambda message: {})
        server.start()
        try:
            handle = server._listener._handle_queue[0]
            advapi = ctypes.WinDLL("advapi32", use_last_error=True)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            advapi.GetSecurityInfo.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            advapi.GetSecurityInfo.restype = wintypes.DWORD
            advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
            advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
            kernel.LocalFree.argtypes = [ctypes.c_void_p]
            descriptor, text = ctypes.c_void_p(), ctypes.c_void_p()
            result = advapi.GetSecurityInfo(handle, 6, 4, None, None, None, None,
                                            ctypes.byref(descriptor))
            self.assertEqual(result, 0)
            try:
                self.assertTrue(advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                    descriptor, 1, 4, ctypes.byref(text), None))
                try:
                    sddl = ctypes.wstring_at(text)
                    self.assertIn(server._listener._sid, sddl)
                    self.assertIn("D:P", sddl)
                    self.assertEqual(sddl.count("("), 1)
                finally:
                    kernel.LocalFree(text)
            finally:
                kernel.LocalFree(descriptor)
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
