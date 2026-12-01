from collections import OrderedDict, defaultdict
from datetime import date, datetime
from pathlib import Path
import re
import threading

from src.excel_safety import safe_load_workbook


def _load_safe_workbook(path, **kwargs):
    return safe_load_workbook(path, allow_macros=False, **kwargs)


load_workbook = _load_safe_workbook


_WORKSHEET_NAMES = (
    "PackageLibrary",
    "ProductLibrary",
    "ProcessLibrary",
    "DataCollectionLibrary",
    "ProductProcessMap",
    "ProcessDataMap",
    "SpecificationLibrary",
)
_WORKBOOK_CACHE_LIMIT = 16


def _records(worksheet):
    rows = worksheet.iter_rows(values_only=True)
    try:
        headers = next(rows)
    except StopIteration:
        return []

    headers = list(headers)
    return [
        dict(zip(headers, row))
        for row in rows
        if any(value is not None for value in row)
    ]


def _normalize(value):
    return "" if value is None else str(value).strip().upper()


def _key(value):
    return re.sub(r"[^A-Z0-9]", "", _normalize(value))


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _load_records(path):
    workbook = load_workbook(
        path,
        data_only=True,
        read_only=True,
    )
    try:
        records = {}
        for name in _WORKSHEET_NAMES:
            if name not in workbook.sheetnames:
                records[name] = None
                continue

            worksheet = workbook[name]
            worksheet.reset_dimensions()
            records[name] = _records(worksheet)
        return records
    finally:
        workbook.close()


class RequirementEngine:
    _cache = OrderedDict()
    _cache_lock = threading.Lock()

    def __init__(self, path, product_code=None):
        self.path = Path(path)
        self.product_code = product_code

    @classmethod
    def _cached_records(cls, path):
        resolved_path = path.resolve()
        file_stat = resolved_path.stat()
        cache_key = (
            str(resolved_path),
            file_stat.st_mtime_ns,
            file_stat.st_size,
        )

        with cls._cache_lock:
            cached = cls._cache.get(cache_key)
            if cached is not None:
                cls._cache.move_to_end(cache_key)
                return cached

        records = _load_records(resolved_path)

        with cls._cache_lock:
            cached = cls._cache.get(cache_key)
            if cached is not None:
                cls._cache.move_to_end(cache_key)
                return cached

            for stale_key in list(cls._cache):
                if stale_key[0] == str(resolved_path):
                    del cls._cache[stale_key]

            cls._cache[cache_key] = records
            while len(cls._cache) > _WORKBOOK_CACHE_LIMIT:
                cls._cache.popitem(last=False)

        return records

    def search(self, query):
        records = self._cached_records(self.path)
        query = _normalize(query)
        query_key = _key(query)

        if self.product_code:
            product_code = _normalize(self.product_code)
            if query_key != _key(product_code):
                return {
                    "status": "NOT_FOUND",
                    "message": "Package or Product not found",
                }
            packages = []
            products = [{
                "ProductCode": product_code,
                "ProductName": product_code,
                "PackageCode": "",
            }]
        else:
            packages = records["PackageLibrary"] or []
            products = records["ProductLibrary"] or []

        products_by_identifier = {}
        for product in products:
            products_by_identifier.setdefault(
                _key(product["ProductCode"]), product
            )
            products_by_identifier.setdefault(
                _key(product.get("ProductName")), product
            )

        packages_by_identifier = {}
        packages_by_code = {}
        for package in packages:
            packages_by_identifier.setdefault(
                _key(package["PackageCode"]), package
            )
            packages_by_identifier.setdefault(
                _key(package.get("PackageName")), package
            )
            packages_by_code.setdefault(
                _normalize(package["PackageCode"]), package
            )

        product_row = products_by_identifier.get(query_key)
        product = dict(product_row) if product_row else None
        package = packages_by_identifier.get(query_key)

        if package and not product:
            return {
                "status": "COMPLETED",
                "entityType": "PACKAGE",
                "package": dict(package),
                "products": [
                    dict(item)
                    for item in products
                    if _normalize(item["PackageCode"])
                    == _normalize(package["PackageCode"])
                ],
            }

        if not product:
            return {
                "status": "NOT_FOUND",
                "message": "Package or Product not found",
            }

        required_sheets = (
            "ProcessLibrary",
            "DataCollectionLibrary",
            "ProductProcessMap",
            "ProcessDataMap",
            "SpecificationLibrary",
        )
        for sheet_name in required_sheets:
            if records[sheet_name] is None:
                raise KeyError(sheet_name)

        package = packages_by_code.get(
            _normalize(product["PackageCode"]),
            {"PackageCode": "", "PackageName": ""},
        )

        process_library = {
            _normalize(row["ProcessCode"]): row
            for row in records["ProcessLibrary"]
        }
        data_library = {
            _normalize(row["DataCode"]): row
            for row in records["DataCollectionLibrary"]
        }

        product_code = _normalize(product["ProductCode"])
        process_maps = [
            row
            for row in records["ProductProcessMap"]
            if _normalize(row["ProductCode"]) == product_code
            and _normalize(row.get("Status")) == "ACTIVE"
        ]
        process_maps.sort(key=lambda row: row.get("ProcessOrder", 999))

        data_maps_by_process = defaultdict(list)
        for row in records["ProcessDataMap"]:
            if (
                _normalize(row["ProductCode"]) == product_code
                and _normalize(row.get("Status")) == "ACTIVE"
            ):
                data_maps_by_process[_normalize(row["ProcessCode"])].append(row)

        for rows in data_maps_by_process.values():
            rows.sort(key=lambda row: row.get("DisplayOrder", 999))

        specifications = {}
        for row in records["SpecificationLibrary"]:
            if (
                _normalize(row["ProductCode"]) == product_code
                and _normalize(row.get("Status")) in ("ACTIVE", "APPROVED")
            ):
                specification_key = (
                    _normalize(row["ProductCode"]),
                    _normalize(row["ProcessCode"]),
                    _normalize(row["DataCode"]),
                )
                specifications.setdefault(specification_key, []).append(row)

        selected_specifications = {}
        for specification_key, candidates in specifications.items():
            candidates.sort(
                key=lambda row: (
                    _as_date(row.get("EffectiveFrom")) or date.min,
                    _normalize(row.get("Revision")),
                ),
                reverse=True,
            )
            selected_specifications[specification_key] = candidates[0]

        processes = []
        for process_map in process_maps:
            process_code = _normalize(process_map["ProcessCode"])
            process = dict(
                process_library.get(
                    process_code,
                    {
                        "ProcessCode": process_map["ProcessCode"],
                        "ProcessName": process_map["ProcessCode"],
                    },
                )
            )
            items = []
            for data_map in data_maps_by_process.get(process_code, ()):
                data_code = _normalize(data_map["DataCode"])
                specification_key = (
                    product_code,
                    process_code,
                    data_code,
                )
                specification = selected_specifications.get(
                    specification_key,
                    {},
                )
                data_definition = data_library.get(data_code, {})
                item = dict(data_map)
                item.update({
                    "DataName": (
                        data_definition.get("DataName")
                        or data_map["DataCode"]
                    ),
                    "DataType": (
                        data_definition.get("DataType") or "UNKNOWN"
                    ),
                    "LSL": specification.get("LSL"),
                    "Target": specification.get("Target"),
                    "USL": specification.get("USL"),
                    "ExpectedValue": specification.get("ExpectedValue"),
                    "StandardUnit": specification.get("StandardUnit"),
                    "Revision": specification.get("Revision"),
                    "SpecificationStatus": (
                        "AVAILABLE" if specification else "NO_SPEC"
                    ),
                })
                items.append(item)

            process["DataCollection"] = items
            processes.append(process)

        return {
            "status": "COMPLETED",
            "entityType": "PRODUCT",
            "package": dict(package),
            "product": product,
            "processes": processes,
        }
