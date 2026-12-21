from pathlib import Path
import importlib.util
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "web-app-localhost" / "scripts" / "serve_local.py"
SPEC = importlib.util.spec_from_file_location("setu_serve_local", SCRIPT)
SERVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SERVER)


class LocalServerPortTests(unittest.TestCase):
    def test_inference_ports_are_reserved(self):
        for port in (8100, 11434, 63294):
            with self.subTest(port=port):
                self.assertFalse(SERVER._try_bind(port))

    def test_auto_selection_starts_in_static_web_range(self):
        with patch.object(SERVER, "_try_bind", side_effect=lambda port: port == 8080):
            self.assertEqual(SERVER.pick_free_port(8100), 8080)


if __name__ == "__main__":
    unittest.main()
