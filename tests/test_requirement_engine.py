from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook, load_workbook

from src.requirement_engine import RequirementEngine


class RequirementEngineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-requirement-engine-"
        )
        self.workbook_path = Path(self.temporary.name) / "requirements.xlsx"
        RequirementEngine._cache.clear()
        self._write_workbook("Old measurement name")

    def tearDown(self):
        RequirementEngine._cache.clear()
        self.temporary.cleanup()

    def _write_workbook(self, data_name):
        workbook = Workbook()
        workbook.remove(workbook.active)

        package_sheet = workbook.create_sheet("PackageLibrary")
        package_sheet.append(["PackageCode", "PackageName"])
        package_sheet.append(["PKG-1", "Package One"])

        product_sheet = workbook.create_sheet("ProductLibrary")
        product_sheet.append(["ProductCode", "ProductName", "PackageCode"])
        product_sheet.append(["PROD-1", "Product One", "PKG-1"])

        process_sheet = workbook.create_sheet("ProcessLibrary")
        process_sheet.append(["ProcessCode", "ProcessName"])
        process_sheet.append(["PROC-1", "Process One"])

        data_sheet = workbook.create_sheet("DataCollectionLibrary")
        data_sheet.append(["DataCode", "DataName", "DataType"])
        data_sheet.append(["DATA-1", data_name, "NUMBER"])

        product_process_sheet = workbook.create_sheet("ProductProcessMap")
        product_process_sheet.append(
            ["ProductCode", "ProcessCode", "Status", "ProcessOrder"]
        )
        product_process_sheet.append(["PROD-1", "PROC-1", "ACTIVE", 1])

        process_data_sheet = workbook.create_sheet("ProcessDataMap")
        process_data_sheet.append(
            ["ProductCode", "ProcessCode", "DataCode", "Status", "DisplayOrder"]
        )
        process_data_sheet.append(
            ["PROD-1", "PROC-1", "DATA-1", "ACTIVE", 1]
        )

        specification_sheet = workbook.create_sheet("SpecificationLibrary")
        specification_sheet.append([
            "ProductCode", "ProcessCode", "DataCode", "Status",
            "EffectiveFrom", "Revision", "LSL", "Target", "USL",
        ])
        specification_sheet.append([
            "PROD-1", "PROC-1", "DATA-1", "ACTIVE",
            "2025-01-01", "A", 1, 5, 9,
        ])
        specification_sheet.append([
            "PROD-1", "PROC-1", "DATA-1", "APPROVED",
            "2026-01-01", "B", 2, 6, 10,
        ])

        workbook.save(self.workbook_path)
        workbook.close()

    def _inflate_specification_sheet_dimension(self):
        rewritten_path = self.workbook_path.with_suffix(".rewritten.xlsx")
        with ZipFile(self.workbook_path) as source, ZipFile(
            rewritten_path, "w", ZIP_DEFLATED
        ) as target:
            for entry in source.infolist():
                content = source.read(entry.filename)
                if entry.filename == "xl/worksheets/sheet7.xml":
                    content = content.replace(
                        b'<dimension ref="A1:I3"/>',
                        b'<dimension ref="A1:M1048543"/>',
                    )
                target.writestr(entry, content)
        rewritten_path.replace(self.workbook_path)

    def test_search_caches_workbook_and_returns_latest_active_specification(self):
        with patch(
            "src.requirement_engine.load_workbook",
            wraps=load_workbook,
        ) as load:
            result = RequirementEngine(self.workbook_path).search("prod-1")
            repeated_result = RequirementEngine(self.workbook_path).search(
                "Product One"
            )

        self.assertEqual(load.call_count, 1)
        self.assertEqual(result["entityType"], "PRODUCT")
        self.assertEqual(result["processes"][0]["ProcessName"], "Process One")
        item = result["processes"][0]["DataCollection"][0]
        self.assertEqual(item["DataName"], "Old measurement name")
        self.assertEqual((item["LSL"], item["Target"], item["USL"]), (2, 6, 10))
        self.assertEqual(item["Revision"], "B")
        self.assertEqual(
            repeated_result["processes"][0]["DataCollection"][0]["Revision"],
            "B",
        )
        result["product"]["ProductName"] = "Changed by caller"
        fresh_result = RequirementEngine(self.workbook_path).search("PROD-1")
        self.assertEqual(fresh_result["product"]["ProductName"], "Product One")

    def test_cache_refreshes_after_active_workbook_changes(self):
        engine = RequirementEngine(self.workbook_path)
        self.assertEqual(
            engine.search("PROD-1")["processes"][0]["DataCollection"][0]["DataName"],
            "Old measurement name",
        )

        self._write_workbook("New measurement name")

        result = engine.search("PROD-1")
        self.assertEqual(
            result["processes"][0]["DataCollection"][0]["DataName"],
            "New measurement name",
        )

    def test_package_search_returns_all_products_for_that_package(self):
        result = RequirementEngine(self.workbook_path).search("Package One")

        self.assertEqual(result["entityType"], "PACKAGE")
        self.assertEqual(result["package"]["PackageCode"], "PKG-1")
        self.assertEqual(len(result["products"]), 1)
        self.assertEqual(result["products"][0]["ProductCode"], "PROD-1")

    def test_search_ignores_inflated_empty_worksheet_dimensions(self):
        self._inflate_specification_sheet_dimension()

        result = RequirementEngine(self.workbook_path).search("PROD-1")

        item = result["processes"][0]["DataCollection"][0]
        self.assertEqual(item["Revision"], "B")
        self.assertEqual((item["LSL"], item["Target"], item["USL"]), (2, 6, 10))


if __name__ == "__main__":
    unittest.main()
