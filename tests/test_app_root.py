import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_with_env(code, extra_env):
    env = os.environ.copy()
    env.pop("NPI_APP_ROOT", None)
    env.pop("NPI_CONFIG_ROOT", None)
    env.update(extra_env)
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"Subprocess failed (exit {result.returncode}):\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return json.loads(result.stdout)


class AppRootUnificationTests(unittest.TestCase):
    def test_runtime_paths_resolve_under_npi_app_root_and_static_stays_in_code_dir(self):
        with tempfile.TemporaryDirectory(prefix="npi-app-root-") as tmp:
            external_root = Path(tmp).resolve()
            probe = """
import json
from pathlib import Path
import app as app_factory
import app.routes.admin as admin_route
import app.routes.auth as auth_route
import app.routes.dashboard as dashboard_route
import app.routes.requests as requests_route
import app.routes.requirements as requirements_route
import app.routes.submissions as submissions_route
import app.routes.tickets as tickets_route
import scripts.backup_data as backup_script
import src.database as db_mod
import src.process_template_engine as tpl_mod
import src.requirement_file_manager as rfm_mod

flask_app = app_factory.create_app()

payload = {
    "get_application_root": str(db_mod.get_application_root()),
    "db_project_root": str(db_mod.PROJECT_ROOT),
    "db_path": str(db_mod.DATABASE_PATH),
    "dashboard_db_path": str(dashboard_route.database.database_path),
    "requests_db_path": str(requests_route.database.database_path),
    "submissions_db_path": str(submissions_route.DATABASE_PATH),
    "submissions_engine_db_path": str(submissions_route.database.database_path),
    "config_root": str(rfm_mod.CONFIG_ROOT),
    "rfm_active_file": str(rfm_mod.ACTIVE_FILE_PATH),
    "rfm_product_dir": str(rfm_mod.PRODUCT_ACTIVE_DIRECTORY),
    "rfm_catalog_path": str(rfm_mod.PRODUCT_CATALOG_PATH),
    "tpl_dir": str(tpl_mod.PROCESS_TEMPLATE_DIRECTORY),
    "tpl_active_req": str(tpl_mod.ACTIVE_REQUIREMENT_PATH),
    "tpl_product_req_dir": str(tpl_mod.PRODUCT_REQUIREMENT_DIRECTORY),
    "submissions_storage": str(submissions_route.STORAGE_PATH),
    "submissions_engine_storage": str(submissions_route.submission_engine.storage),
    "process_docs_dir": str(requirements_route.PROCESS_DOCUMENT_DIRECTORY),
    "ticket_attachments_dir": str(tickets_route.TICKET_ATTACHMENT_DIRECTORY),
    "backup_project_root": str(backup_script.PROJECT_ROOT),
    "backup_db_path": str(backup_script.DATABASE_PATH),
    "backup_default_dir": str(backup_script.DEFAULT_BACKUP_DIRECTORY),
    "app_static_dir": str(app_factory.STATIC_DIRECTORY),
    "flask_static_folder": str(Path(flask_app.static_folder).resolve()),
    "admin_static_dir": str(admin_route.STATIC_DIRECTORY),
    "auth_static_dir": str(auth_route.STATIC_DIRECTORY),
}
print(json.dumps(payload))
"""
            data = _run_with_env(probe, {"NPI_APP_ROOT": str(external_root)})

            expected_db = str(external_root / "data" / "npi_requests.db")
            self.assertEqual(data["get_application_root"], str(external_root))
            self.assertEqual(data["db_project_root"], str(external_root))
            self.assertEqual(data["db_path"], expected_db)
            self.assertEqual(data["dashboard_db_path"], expected_db)
            self.assertEqual(data["requests_db_path"], expected_db)
            self.assertEqual(data["submissions_db_path"], expected_db)
            self.assertEqual(data["submissions_engine_db_path"], expected_db)

            self.assertEqual(data["config_root"], str(external_root / "config"))
            self.assertEqual(
                data["rfm_active_file"],
                str(external_root / "config" / "active" / "npi_collection_library.xlsx"),
            )
            self.assertEqual(
                data["rfm_product_dir"],
                str(external_root / "config" / "products"),
            )
            self.assertEqual(
                data["rfm_catalog_path"],
                str(external_root / "config" / "product-catalog" / "Product_Library.xlsx"),
            )

            self.assertEqual(
                data["tpl_dir"],
                str(external_root / "storage" / "process_templates"),
            )
            self.assertEqual(
                data["tpl_active_req"],
                str(external_root / "config" / "active" / "npi_collection_library.xlsx"),
            )
            self.assertEqual(
                data["tpl_product_req_dir"],
                str(external_root / "config" / "products"),
            )
            self.assertEqual(
                data["submissions_storage"],
                str(external_root / "storage" / "submissions"),
            )
            self.assertEqual(
                data["submissions_engine_storage"],
                str(external_root / "storage" / "submissions"),
            )
            self.assertEqual(
                data["process_docs_dir"],
                str(external_root / "storage" / "process_documents"),
            )
            self.assertEqual(
                data["ticket_attachments_dir"],
                str(external_root / "storage" / "ticket_attachments"),
            )

            self.assertEqual(data["backup_project_root"], str(external_root))
            self.assertEqual(data["backup_db_path"], expected_db)
            self.assertEqual(
                data["backup_default_dir"],
                str(external_root / "backups"),
            )

            # Static assets must remain anchored to the repository code directory
            expected_static = str((REPO_ROOT / "static").resolve())
            self.assertEqual(data["app_static_dir"], expected_static)
            self.assertEqual(data["flask_static_folder"], expected_static)
            self.assertEqual(data["admin_static_dir"], expected_static)
            self.assertEqual(data["auth_static_dir"], expected_static)

    def test_npi_config_root_override_propagates_with_npi_app_root(self):
        with tempfile.TemporaryDirectory(prefix="npi-app-root-") as app_tmp, \
             tempfile.TemporaryDirectory(prefix="npi-cfg-root-") as cfg_tmp:
            external_root = Path(app_tmp).resolve()
            custom_config = Path(cfg_tmp).resolve()
            probe = """
import json
import app as _app_pkg
import src.process_template_engine as tpl_mod
import src.requirement_file_manager as rfm_mod

print(json.dumps({
    "config_root": str(rfm_mod.CONFIG_ROOT),
    "tpl_active_req": str(tpl_mod.ACTIVE_REQUIREMENT_PATH),
    "tpl_product_req_dir": str(tpl_mod.PRODUCT_REQUIREMENT_DIRECTORY),
    "tpl_dir": str(tpl_mod.PROCESS_TEMPLATE_DIRECTORY),
}))
"""
            data = _run_with_env(
                probe,
                {
                    "NPI_APP_ROOT": str(external_root),
                    "NPI_CONFIG_ROOT": str(custom_config),
                },
            )
            self.assertEqual(data["config_root"], str(custom_config))
            self.assertEqual(
                data["tpl_active_req"],
                str(custom_config / "active" / "npi_collection_library.xlsx"),
            )
            self.assertEqual(
                data["tpl_product_req_dir"],
                str(custom_config / "products"),
            )
            self.assertEqual(
                data["tpl_dir"],
                str(external_root / "storage" / "process_templates"),
            )

    def test_backup_script_defaults_operate_on_external_npi_app_root(self):
        with tempfile.TemporaryDirectory(prefix="npi-app-root-") as tmp:
            external_root = Path(tmp).resolve()
            (external_root / "config" / "active").mkdir(parents=True, exist_ok=True)
            (external_root / "config" / "active" / "marker.txt").write_text(
                "external-config",
                encoding="utf-8",
            )
            (external_root / "storage" / "submissions").mkdir(parents=True, exist_ok=True)
            (external_root / "storage" / "submissions" / "sample.txt").write_text(
                "external-submission",
                encoding="utf-8",
            )
            probe = """
import json
import zipfile
from src.database import DATABASE_PATH, ensure_core_schema
import scripts.backup_data as backup_script

ensure_core_schema(DATABASE_PATH)
archive_path = backup_script.create_backup(
    backup_script.DATABASE_PATH,
    backup_script.PROJECT_ROOT,
    backup_script.DEFAULT_BACKUP_DIRECTORY,
)
with zipfile.ZipFile(archive_path, "r") as zf:
    names = sorted(zf.namelist())
print(json.dumps({
    "archive_path": str(archive_path),
    "names": names,
}))
"""
            data = _run_with_env(probe, {"NPI_APP_ROOT": str(external_root)})
            archive_path = Path(data["archive_path"])
            self.assertTrue(archive_path.is_file())
            self.assertEqual(archive_path.parent, external_root / "backups")
            self.assertIn("data/npi_requests.db", data["names"])
            self.assertIn("config/active/marker.txt", data["names"])
            self.assertIn("storage/submissions/sample.txt", data["names"])

    def test_containment_rejects_escapes_outside_external_npi_app_root(self):
        with tempfile.TemporaryDirectory(prefix="npi-app-root-") as tmp:
            external_root = Path(tmp).resolve()
            outside_file = external_root.parent / f"{external_root.name}_outside.txt"
            outside_file.write_text("secret", encoding="utf-8")
            try:
                probe = f"""
import json
from pathlib import Path
from app.security import resolve_path_within
import app.routes.submissions as submissions_route
import src.process_template_engine as tpl_mod

external_root = Path({str(external_root)!r}).resolve()
outside_file = Path({str(outside_file)!r}).resolve()
storage_root = submissions_route.STORAGE_PATH

results = {{}}

for label, base, target in (
    ("parent_traversal", storage_root, storage_root / ".." / ".." / outside_file.name),
    ("absolute_outside", storage_root, outside_file),
    ("sibling_prefix", external_root, outside_file),
    ("root_itself", storage_root, storage_root),
):
    try:
        resolve_path_within(base, target)
        results[label] = "ALLOWED"
    except ValueError:
        results[label] = "REJECTED"

# Valid child inside external storage must succeed
valid_child = storage_root / "REQ-1" / "version_001" / "original.xlsx"
resolved_valid = resolve_path_within(storage_root, valid_child)
results["valid_child_ok"] = resolved_valid.is_relative_to(storage_root.resolve())

# Submission path resolver must reject traversal outside external STORAGE_PATH
results["submission_escape"] = (
    submissions_route.resolve_submission_file({{"stored_path": str(outside_file)}})
    is None
)
results["submission_rel_escape"] = (
    submissions_route.resolve_submission_file(
        {{"stored_path": "../../" + outside_file.name}}
    )
    is None
)

# Template paths must reject traversal-only segments
try:
    tpl_mod.template_paths("..", "PROC1", create_dir=False)
    results["tpl_escape"] = "ALLOWED"
except ValueError:
    results["tpl_escape"] = "REJECTED"

print(json.dumps(results))
"""
                data = _run_with_env(probe, {"NPI_APP_ROOT": str(external_root)})
                self.assertEqual(data["parent_traversal"], "REJECTED")
                self.assertEqual(data["absolute_outside"], "REJECTED")
                self.assertEqual(data["sibling_prefix"], "REJECTED")
                self.assertEqual(data["root_itself"], "REJECTED")
                self.assertTrue(data["valid_child_ok"])
                self.assertTrue(data["submission_escape"])
                self.assertTrue(data["submission_rel_escape"])
                self.assertEqual(data["tpl_escape"], "REJECTED")
            finally:
                outside_file.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
