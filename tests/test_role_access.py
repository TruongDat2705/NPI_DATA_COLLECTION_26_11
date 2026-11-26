import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.admin import admin_blueprint
from app.routes.requests import request_blueprint
from app.routes.submissions import submission_blueprint


class RoleTestUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role


class RoleAccessTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "1": RoleTestUser(1, "OWNER"),
            "2": RoleTestUser(2, "OPERATOR"),
            "3": RoleTestUser(3, "ADMIN"),
        }
        app = Flask(__name__)
        app.secret_key = "role-access-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(request_blueprint)
        app.register_blueprint(submission_blueprint)
        app.register_blueprint(admin_blueprint)
        self.client = app.test_client()

    def request_as(self, user_id, method, path, **kwargs):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.open(path, method=method, **kwargs)

    def test_only_owner_can_review_submissions(self):
        for role_user_id in (2, 3):
            response = self.request_as(
                role_user_id,
                "POST",
                "/api/requests/REQ-1/approve",
                json={},
            )
            self.assertEqual(response.status_code, 403)

    def test_only_admin_can_override_request_status(self):
        response = self.request_as(
            1,
            "POST",
            "/api/admin/requests/REQ-1/status",
            json={"newStatus": "CANCELLED", "note": "test"},
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_cannot_upload_and_operator_cannot_create_group(self):
        upload_response = self.request_as(
            1,
            "POST",
            "/api/requests/REQ-1/upload",
        )
        group_response = self.request_as(
            2,
            "POST",
            "/api/request-groups",
            json={},
        )
        self.assertEqual(upload_response.status_code, 403)
        self.assertEqual(group_response.status_code, 403)

    def test_only_owner_can_cancel_or_update_due_date(self):
        for role_user_id in (2, 3):
            cancel_resp = self.request_as(
                role_user_id,
                "POST",
                "/api/request-groups/GRP-1/cancel",
                json={"note": "test"},
            )
            due_resp = self.request_as(
                role_user_id,
                "POST",
                "/api/request-groups/GRP-1/due-date",
                json={"dueDate": "2027-01-15"},
            )
            self.assertEqual(cancel_resp.status_code, 403)
            self.assertEqual(due_resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
