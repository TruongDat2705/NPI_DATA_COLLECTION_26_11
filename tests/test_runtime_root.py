import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class RuntimeRootTests(unittest.TestCase):
    def test_every_runtime_surface_uses_external_root_but_static_stays_with_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = dict(os.environ, NPI_APP_ROOT=str(root))
            environment.pop("NPI_CONFIG_ROOT", None)
            code = """
from pathlib import Path
import os
from src import database, requirement_file_manager, process_template_engine
from app.routes import submissions, requirements, tickets
from app import STATIC_DIRECTORY
root = Path(os.environ['NPI_APP_ROOT'])
assert database.DATABASE_PATH == root / 'data' / 'npi_requests.db'
assert submissions.DATABASE_PATH == database.DATABASE_PATH
assert submissions.STORAGE_PATH == root / 'storage' / 'submissions'
assert requirements.PROCESS_DOCUMENT_DIRECTORY == root / 'storage' / 'process_documents'
assert tickets.TICKET_ATTACHMENT_DIRECTORY == root / 'storage' / 'ticket_attachments'
assert requirement_file_manager.CONFIG_ROOT == root / 'config'
assert process_template_engine.PROCESS_TEMPLATE_DIRECTORY == root / 'storage' / 'process_templates'
assert process_template_engine.PRODUCT_REQUIREMENT_DIRECTORY == root / 'config' / 'products'
assert STATIC_DIRECTORY == Path.cwd() / 'static'
"""
            result = subprocess.run(
                [sys.executable, "-c", code], env=environment,
                capture_output=True, text=True,
                cwd=Path(__file__).resolve().parents[1],
            )
            self.assertEqual(result.returncode, 0, result.stderr)
