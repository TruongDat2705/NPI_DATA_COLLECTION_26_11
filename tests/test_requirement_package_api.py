import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import requirements


class RequirementPackageUser(UserMixin):
    id = "1"


class RequirementPackageApiTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.secret_key = "requirement-package-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda _: RequirementPackageUser())
        app.register_blueprint(requirements.requirement_blueprint)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = RequirementPackageUser.id
            session["_fresh"] = True
        self.catalog = [
            {
                "packageCode": "PKG-1",
                "packageName": "Package One",
                "productCode": "PROD-1",
                "productName": "Product One",
                "status": "ACTIVE",
            },
            {
                "packageCode": "PKG-1",
                "packageName": "Package One",
                "productCode": "PROD-2",
                "productName": "Product Two",
                "status": "ACTIVE",
            },
            {
                "packageCode": "PKG-2",
                "packageName": "Package Two",
                "productCode": "PROD-3",
                "productName": "Product Three",
                "status": "INACTIVE",
            },
        ]

    def test_lists_unique_packages_with_active_products(self):
        with patch.object(
            requirements,
            "read_product_catalog",
            return_value=self.catalog,
        ):
            response = self.client.get("/api/requirement/packages")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["packages"],
            [{"packageCode": "PKG-1", "packageName": "Package One"}],
        )

    def test_filters_product_choices_by_package(self):
        with patch.object(
            requirements,
            "read_product_catalog",
            return_value=self.catalog,
        ):
            response = self.client.get(
                "/api/requirement/products?packageCode=PKG-1"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["productCode"] for item in response.get_json()["products"]],
            ["PROD-1", "PROD-2"],
        )


if __name__ == "__main__":
    unittest.main()
