from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import (
    request_groups,
    requests as requests_route,
    requirements as requirements_route,
)
from src.activity import ensure_activity_schema
import src.requirement_file_manager as rfm
from src.request_engine import RequestEngine


class ClosingDatabase:
    def __init__(self, database_path):
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


class CatalogActor(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role, name):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = name
        self.username = name.lower().replace(" ", "-")


class OwnerCatalogAndProcessGroupsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="npi-catalog-groups-")
        root = Path(self.temp_dir.name)
        self.config_root = root / "config"
        self.db_path = root / "test.db"
        ensure_activity_schema(self.db_path)

        conn = sqlite3.connect(self.db_path)
        try:
            conn.executemany(
                """
                INSERT INTO users (
                    user_id, username, email, password_hash, display_name,
                    requested_role, approved_role, account_status,
                    requested_at_utc, is_active
                ) VALUES (?, ?, ?, 'x', ?, ?, ?, 'ACTIVE', '2026-01-01T00:00:00Z', 1)
                """,
                [
                    (11, "owner1", "owner1@example.com", "Owner One", "OWNER", "OWNER"),
                    (21, "op1", "op1@example.com", "Operator One", "OPERATOR", "OPERATOR"),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        self.users = {
            "11": CatalogActor(11, "OWNER", "Owner One"),
            "21": CatalogActor(21, "OPERATOR", "Operator One"),
        }
        self.db = ClosingDatabase(self.db_path)
        self.engine = RequestEngine(self.db)

        self._orig_req_db = requests_route.database
        self._orig_req_engine = requests_route.request_engine
        requests_route.database = self.db
        requests_route.request_engine = self.engine
        request_groups.database = self.db
        request_groups.request_engine = self.engine

        self._env_patch = patch.dict(os.environ, {"NPI_CONFIG_ROOT": str(self.config_root)})
        self._env_patch.start()

        self._patches = [
            patch.object(rfm, "CONFIG_ROOT", self.config_root),
            patch.object(rfm, "ACTIVE_DIRECTORY", self.config_root / "active"),
            patch.object(rfm, "ARCHIVE_DIRECTORY", self.config_root / "archive"),
            patch.object(rfm, "STAGING_DIRECTORY", self.config_root / "staging"),
            patch.object(rfm, "PRODUCT_ACTIVE_DIRECTORY", self.config_root / "products"),
            patch.object(rfm, "PRODUCT_ARCHIVE_DIRECTORY", self.config_root / "product-archives"),
            patch.object(rfm, "PRODUCT_CATALOG_DIRECTORY", self.config_root / "product-catalog"),
            patch.object(rfm, "PRODUCT_CATALOG_PATH", self.config_root / "product-catalog" / "Product_Library.xlsx"),
            patch.object(rfm, "PRODUCT_CATALOG_ARCHIVE_DIRECTORY", self.config_root / "product-catalog" / "archive"),
            patch.object(requirements_route, "PRODUCT_ACTIVE_DIRECTORY", self.config_root / "products"),
        ]
        for p in self._patches:
            p.start()

        app = Flask(__name__)
        app.secret_key = "catalog-group-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda uid: self.users.get(uid))
        app.register_blueprint(requirements_route.requirement_blueprint)
        app.register_blueprint(requests_route.request_blueprint)
        self.client = app.test_client()

    def tearDown(self):
        requests_route.database = self._orig_req_db
        requests_route.request_engine = self._orig_req_engine
        request_groups.database = self._orig_req_db
        request_groups.request_engine = self._orig_req_engine
        for p in reversed(self._patches):
            p.stop()
        self._env_patch.stop()
        self.temp_dir.cleanup()

    def _login(self, uid):
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(uid)
            sess["_fresh"] = True

    def test_owner_can_add_product_clone_and_add_process_with_group(self):
        # Operator forbidden from adding product
        self._login(21)
        self.assertEqual(
            self.client.post(
                "/api/requirements/products",
                json={"packageCode": "APM", "productCode": "APM99", "productName": "APM99"},
            ).status_code,
            403,
        )

        # Owner adds first product
        self._login(11)
        create_prod = self.client.post(
            "/api/requirements/products",
            json={"packageCode": "APM", "productCode": "APM99", "productName": "APM99 Module"},
        )
        self.assertEqual(create_prod.status_code, 201, create_prod.get_json())

        # Duplicate product rejected
        dup_prod = self.client.post(
            "/api/requirements/products",
            json={"packageCode": "APM", "productCode": "APM99", "productName": "Duplicate"},
        )
        self.assertEqual(dup_prod.status_code, 400)

        # Path traversal product code rejected
        bad_prod = self.client.post(
            "/api/requirements/products",
            json={"packageCode": "APM", "productCode": "../EVIL", "productName": "Bad"},
        )
        self.assertEqual(bad_prod.status_code, 400)

        # Owner adds WAFER_SAW_WASH + a custom step in DEFAULT group
        add_proc1 = self.client.post(
            "/api/requirements/products/APM99/processes",
            json={
                "processCode": "WAFER_SAW_WASH",
                "processName": "WAFER SAW WASH",
                "processOrder": 1,
                "groupCode": "WAFER_SAW",
                "items": [
                    {
                        "DataCode": "TOP_SIDE_CHIPPING",
                        "DataName": "Top Side Chipping",
                        "DataType": "NUMBER",
                        "USL": "25",
                        "StandardUnit": "um",
                    }
                ],
            },
        )
        self.assertEqual(add_proc1.status_code, 201, add_proc1.get_json())

        # Clone into APM100
        clone_resp = self.client.post(
            "/api/requirements/products",
            json={
                "packageCode": "APM",
                "productCode": "APM100",
                "productName": "APM100 Clone",
                "cloneFromProductCode": "APM99",
            },
        )
        self.assertEqual(clone_resp.status_code, 201, clone_resp.get_json())

        req_lookup = self.client.get("/api/requirement?q=APM100")
        self.assertEqual(req_lookup.status_code, 200, req_lookup.get_json())
        procs = req_lookup.get_json()["processes"]
        self.assertEqual(len(procs), 1)
        self.assertEqual(procs[0]["ProcessCode"], "WAFER_SAW_WASH")
        self.assertEqual(procs[0]["ProcessGroup"]["groupCode"], "WAFER_SAW")
        self.assertIn("laserscribe", procs[0]["ProcessGroup"]["rules"]["extraRequestFields"])

    def test_process_group_rules_and_laserscribe_enforcement(self):
        self._login(11)
        # Inspect defaults
        groups_resp = self.client.get("/api/process-groups")
        self.assertEqual(groups_resp.status_code, 200)
        groups = groups_resp.get_json()["groups"]
        saw_group = next(g for g in groups if g["groupCode"] == "WAFER_SAW")
        self.assertIn("WAFER_SAW_WASH", saw_group["processCodes"])
        self.assertIn("AOI_POST_SAW", saw_group["processCodes"])
        self.assertFalse(saw_group["rules"]["highlightTopBackMax"])

        # Non-saw process ignores laserscribe and rejects chipping templateProfile
        non_saw_resp = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [21],
                "lotId": "LOT-1",
                "quantity": "10",
                "laserscribe": "SHOULD_NOT_SAVE",
                "processes": [
                    {
                        "processCode": "LF_ATTACH",
                        "processName": "LF ATTACH",
                        "requiresExcel": False,
                        "templateProfile": "CHIPPING_STANDARD",
                        "items": [],
                    }
                ],
            },
        )
        self.assertEqual(non_saw_resp.status_code, 400)

        non_saw_ok = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [21],
                "lotId": "LOT-1",
                "quantity": "10",
                "laserscribe": "SHOULD_NOT_SAVE",
                "processes": [
                    {
                        "processCode": "LF_ATTACH",
                        "processName": "LF ATTACH",
                        "requiresExcel": False,
                        "items": [],
                    }
                ],
            },
        )
        self.assertEqual(non_saw_ok.status_code, 201, non_saw_ok.get_json())
        non_saw_detail = self.client.get(
            f"/api/request-groups/{non_saw_ok.get_json()['groupId']}"
        ).get_json()
        self.assertEqual(non_saw_detail["laserscribe"], "")

        # Saw process saves laserscribe + templateProfile
        saw_ok = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [21],
                "lotId": "LOT-2",
                "quantity": "25",
                "laserscribe": "LS-WAFER-08",
                "processes": [
                    {
                        "processCode": "WAFER_SAW_WASH",
                        "processName": "WAFER SAW WASH",
                        "requiresExcel": True,
                        "templateProfile": "CHIPPING_BACKSIDE_LENGTH",
                        "items": [{"DataCode": "TOP_SIDE_CHIPPING", "DataName": "Top Side"}],
                    }
                ],
            },
        )
        self.assertEqual(saw_ok.status_code, 201, saw_ok.get_json())
        saw_detail = self.client.get(
            f"/api/request-groups/{saw_ok.get_json()['groupId']}"
        ).get_json()
        self.assertEqual(saw_detail["laserscribe"], "LS-WAFER-08")
        self.assertEqual(saw_detail["processes"][0]["template_profile"], "CHIPPING_BACKSIDE_LENGTH")

        # Update process groups cleanly; Operator forbidden
        self._login(21)
        self.assertEqual(self.client.put("/api/process-groups", json={"groups": groups}).status_code, 403)

    def test_custom_group_fields_per_group_a_vs_b(self):
        self._login(11)
        updated_groups = [
            {
                "groupCode": "GROUP_A_WAFER",
                "groupName": "Group A Wafer",
                "processCodes": ["WAFER_SAW_WASH"],
                "rules": {
                    "extraRequestFields": ["laserscribe"],
                    "templateProfiles": ["CHIPPING_STANDARD"],
                    "parserType": "CHIPPING_FIXED_FORM",
                    "highlightTopBackMax": True,
                    "customFields": [
                        {"label": "Wafer ID", "placeholder": "Enter wafer ID", "required": True},
                    ],
                },
            },
            {
                "groupCode": "GROUP_B_RECIPE",
                "groupName": "Group B Recipe",
                "processCodes": ["LF_ATTACH"],
                "rules": {
                    "extraRequestFields": [],
                    "templateProfiles": [],
                    "parserType": "STANDARD_ANALYSIS_CONFIG",
                    "highlightTopBackMax": False,
                    "customFields": [
                        {"code": "recipe_name", "label": "Recipe Name", "required": False},
                    ],
                },
            },
            {
                "groupCode": "DEFAULT",
                "groupName": "Default Process Group",
                "processCodes": [],
                "isDefault": True,
                "rules": {
                    "extraRequestFields": [],
                    "templateProfiles": [],
                    "parserType": "STANDARD_ANALYSIS_CONFIG",
                    "highlightTopBackMax": False,
                    "customFields": [],
                },
            },
        ]
        put_resp = self.client.put("/api/process-groups", json={"groups": updated_groups})
        self.assertEqual(put_resp.status_code, 200, put_resp.get_json())

        # Group A rejects missing required wafer_id
        missing_a = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [21],
                "laserscribe": "LS-1",
                "extraFields": {"recipe_name": "SHOULD_IGNORE"},
                "processes": [{"processCode": "WAFER_SAW_WASH", "requiresExcel": False, "items": []}],
            },
        )
        self.assertEqual(missing_a.status_code, 400)
        self.assertIn("Wafer ID", missing_a.get_json()["message"])

        # Group A saves wafer_id and ignores Group B's recipe_name
        ok_a = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [21],
                "laserscribe": "LS-1",
                "extraFields": {"wafer_id": "W-99", "recipe_name": "SHOULD_IGNORE"},
                "processes": [{"processCode": "WAFER_SAW_WASH", "requiresExcel": False, "items": []}],
            },
        )
        self.assertEqual(ok_a.status_code, 201, ok_a.get_json())
        detail_a = self.client.get(f"/api/request-groups/{ok_a.get_json()['groupId']}").get_json()
        self.assertEqual(detail_a["extra_fields"].get("wafer_id"), "W-99")
        self.assertEqual(detail_a["extra_field_labels"].get("wafer_id"), "Wafer ID")
        self.assertNotIn("recipe_name", detail_a["extra_fields"])

        # Group B saves recipe_name and ignores Group A's wafer_id
        ok_b = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [21],
                "extraFields": {"wafer_id": "SHOULD_IGNORE", "recipe_name": "RCP-7"},
                "processes": [{"processCode": "LF_ATTACH", "requiresExcel": False, "items": []}],
            },
        )
        self.assertEqual(ok_b.status_code, 201, ok_b.get_json())
        detail_b = self.client.get(f"/api/request-groups/{ok_b.get_json()['groupId']}").get_json()
        self.assertEqual(detail_b["extra_fields"].get("recipe_name"), "RCP-7")
        self.assertEqual(detail_b["extra_field_labels"].get("recipe_name"), "Recipe Name")
        self.assertNotIn("wafer_id", detail_b["extra_fields"])

    def test_owner_can_permanently_edit_and_delete_product_process_and_operator_is_blocked(self):
        self._login(11)
        prod_res = self.client.post(
            "/api/requirements/products",
            json={"packageCode": "APM", "productCode": "APM88", "productName": "APM 88"},
        )
        self.assertEqual(prod_res.status_code, 201, prod_res.get_json())
        add_res = self.client.post(
            "/api/requirements/products/APM88/processes",
            json={
                "processCode": "TEMP_PERM_STEP",
                "processName": "Initial Permanent Step",
                "processOrder": 10,
                "items": [{"DataCode": "D1", "DataName": "Data One", "DataType": "NUMBER"}],
            },
        )
        self.assertEqual(add_res.status_code, 201, add_res.get_json())

        # Operator is blocked from editing or deleting permanent processes
        self._login(21)
        self.assertEqual(
            self.client.put(
                "/api/requirements/products/APM88/processes/TEMP_PERM_STEP",
                json={"processName": "Hacked", "processOrder": 1},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete("/api/requirements/products/APM88/processes/TEMP_PERM_STEP").status_code,
            403,
        )

        # Owner updates name and order permanently
        self._login(11)
        upd_res = self.client.put(
            "/api/requirements/products/APM88/processes/TEMP_PERM_STEP",
            json={"processName": "Updated Permanent Step", "processOrder": 2},
        )
        self.assertEqual(upd_res.status_code, 200, upd_res.get_json())
        self.assertEqual(upd_res.get_json()["process"]["processName"], "Updated Permanent Step")
        self.assertEqual(upd_res.get_json()["process"]["processOrder"], 2)

        req_after_upd = self.client.get("/api/requirement?q=APM88").get_json()
        matched = [p for p in req_after_upd["processes"] if p["ProcessCode"] == "TEMP_PERM_STEP"]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["ProcessName"], "Updated Permanent Step")

        # Owner deletes process permanently
        del_res = self.client.delete("/api/requirements/products/APM88/processes/TEMP_PERM_STEP")
        self.assertEqual(del_res.status_code, 200, del_res.get_json())

        req_after_del = self.client.get("/api/requirement?q=APM88").get_json()
        self.assertFalse(any(p["ProcessCode"] == "TEMP_PERM_STEP" for p in req_after_del["processes"]))


if __name__ == "__main__":
    unittest.main()
