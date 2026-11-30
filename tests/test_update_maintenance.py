import threading
import unittest

from werkzeug.test import Client
from werkzeug.wrappers import Response

from src.update_maintenance import MaintenanceGate


class MaintenanceTests(unittest.TestCase):
    def test_gate_rejects_new_business_requests_and_resume_restores_service(self):
        gate = MaintenanceGate(lambda env, start: Response("ok")(env, start))
        client = Client(gate, Response)
        self.assertEqual(client.get("/").status_code, 200)
        gate.quiesce()
        self.assertEqual(client.post("/api/upload").status_code, 503)
        self.assertEqual(client.get("/login").status_code, 503)
        self.assertEqual(client.get("/health/ready").status_code, 200)
        self.assertEqual(client.get("/api/admin/updates/status").status_code, 200)
        self.assertEqual(client.post("/api/admin/updates/apply").status_code, 503)
        self.assertEqual(gate.in_flight, 0)
        gate.resume()
        self.assertEqual(client.get("/").status_code, 200)

    def test_stream_remains_in_flight_until_closed(self):
        gate = MaintenanceGate(lambda env, start: Response(iter([b"one", b"two"]))(env, start))
        response = Client(gate, Response).get("/stream", buffered=False)
        self.assertEqual(gate.in_flight, 1)
        gate.quiesce()
        self.assertEqual(gate.in_flight, 1)
        response.close()
        self.assertEqual(gate.in_flight, 0)

    def test_exception_and_exhaustion_release_admission_exactly_once(self):
        def fail(env, start):
            raise RuntimeError("fixture error")
        gate = MaintenanceGate(fail)
        with self.assertRaises(RuntimeError):
            Client(gate, Response).get("/")
        self.assertEqual(gate.in_flight, 0)
        gate.application = lambda env, start: Response("ok")(env, start)
        response = Client(gate, Response).get("/", buffered=True)
        response.close()
        self.assertEqual(gate.in_flight, 0)

    def test_in_flight_write_can_finish_while_new_requests_are_denied(self):
        entered, release = threading.Event(), threading.Event()
        def write(env, start):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("write fixture timeout")
            return Response("saved")(env, start)
        gate = MaintenanceGate(write)
        result = []
        thread = threading.Thread(target=lambda: result.append(
            Client(gate, Response).post("/write", buffered=True)))
        thread.start()
        self.assertTrue(entered.wait(5))
        gate.quiesce()
        self.assertEqual(gate.in_flight, 1)
        self.assertEqual(Client(gate, Response).post("/new").status_code, 503)
        release.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result[0].status_code, 200)
        self.assertEqual(gate.in_flight, 0)


if __name__ == "__main__":
    unittest.main()
