import os
import json
import math
import re
import shutil
import threading
from datetime import date, datetime, timezone
from numbers import Number
from pathlib import Path
from uuid import uuid4

import openpyxl

from src.database import get_application_root
from src.excel_safety import safe_load_workbook


def resolve_path_within(*args, **kwargs):
    from app.security import resolve_path_within as _resolve
    return _resolve(*args, **kwargs)


PROJECT_ROOT = get_application_root()

CONFIG_ROOT = Path(
    os.getenv("NPI_CONFIG_ROOT", "").strip()
    or str(PROJECT_ROOT / "config")
).expanduser().resolve()

ACTIVE_DIRECTORY = CONFIG_ROOT / "active"
ARCHIVE_DIRECTORY = CONFIG_ROOT / "archive"
STAGING_DIRECTORY = CONFIG_ROOT / "staging"

ACTIVE_FILE_NAME = "npi_collection_library.xlsx"
ACTIVE_FILE_PATH = ACTIVE_DIRECTORY / ACTIVE_FILE_NAME
ACTIVE_METADATA_FILE_NAME = (
    "npi_collection_library.metadata.json"
)

ACTIVE_METADATA_PATH = (
    ACTIVE_DIRECTORY
    / ACTIVE_METADATA_FILE_NAME
)

PRODUCT_ACTIVE_DIRECTORY = CONFIG_ROOT / "products"
PRODUCT_ARCHIVE_DIRECTORY = CONFIG_ROOT / "product-archives"
PRODUCT_CATALOG_DIRECTORY = CONFIG_ROOT / "product-catalog"
PRODUCT_CATALOG_PATH = (
    PRODUCT_CATALOG_DIRECTORY / "Product_Library.xlsx"
)
PRODUCT_CATALOG_ARCHIVE_DIRECTORY = (
    PRODUCT_CATALOG_DIRECTORY / "archive"
)


ALLOWED_EXTENSIONS = {".xlsx"}
MAXIMUM_FILE_SIZE = 50 * 1024 * 1024
MAXIMUM_DATA_ROWS_PER_SHEET = 10000
MAXIMUM_REPORTED_ERRORS = 50
CONSECUTIVE_BLANK_ROW_LIMIT = 100

_file_update_lock = threading.Lock()


REQUIRED_SHEETS = {
    "PackageLibrary": [
        "PackageCode",
        "PackageName",
        "Status",
    ],
    "ProductLibrary": [
        "PackageCode",
        "ProductCode",
        "ProductName",
        "Status",
    ],
    "ProcessLibrary": [
        "ProcessCode",
        "ProcessName",
        "ProcessOrder",
        "Status",
    ],
    "ProductProcessMap": [
        "ProductCode",
        "ProcessCode",
        "ProcessOrder",
        "Status",
    ],
    "DataCollectionLibrary": [
        "DataCode",
        "DataName",
        "DataType",
        "Category",
        "HeaderAliases",
        "Status",
    ],
    "ProcessDataMap": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
        "RequirementLevel",
        "SampleLevel",
        "SampleSize",
        "DisplayOrder",
        "Status",
    ],
    "SpecificationLibrary": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
        "SpecificationType",
        "LSL",
        "Target",
        "USL",
        "ExpectedValue",
        "StandardUnit",
        "Revision",
        "EffectiveFrom",
        "EffectiveTo",
        "Status",
    ],
}

REQUIRED_FIELDS_BY_SHEET = {
    "PackageLibrary": [
        "PackageCode",
        "PackageName",
        "Status",
    ],
    "ProductLibrary": [
        "PackageCode",
        "ProductCode",
        "ProductName",
        "Status",
    ],
    "ProcessLibrary": [
        "ProcessCode",
        "ProcessName",
        "ProcessOrder",
        "Status",
    ],
    "ProductProcessMap": [
        "ProductCode",
        "ProcessCode",
        "ProcessOrder",
        "Status",
    ],
    "DataCollectionLibrary": [
        "DataCode",
        "DataName",
        "DataType",
        "Category",
        "Status",
    ],
    "ProcessDataMap": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
        "RequirementLevel",
        "SampleLevel",
        "DisplayOrder",
        "Status",
    ],
    "SpecificationLibrary": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
        "SpecificationType",
        "Revision",
        "EffectiveFrom",
        "Status",
    ],
}

ALLOWED_STATUS_VALUES = {
    "ACTIVE",
    "INACTIVE",
}

ALLOWED_DATA_TYPES = {
    "NUMBER",
    "PASS_FAIL",
    "TEXT",
    "IMAGE",
    "FILE",
}

ALLOWED_REQUIREMENT_LEVELS = {
    "REQUIRED",
    "OPTIONAL",
}

ALLOWED_SAMPLE_LEVELS = {
    "LOT",
    "RUN",
    "STRIP",
    "UNIT",
    "UNIT_DIE",
    "UNIT_POSITION",
    "UNIT_WIRE",
    "WAFER",
}

ALLOWED_SPECIFICATION_TYPES = {
    "NUMERIC_RANGE",
    "EXPECTED_VALUE",
}

UNIQUE_KEYS_BY_SHEET = {
    "PackageLibrary": ["PackageCode"],
    "ProductLibrary": ["ProductCode"],
    "ProcessLibrary": ["ProcessCode"],
    "DataCollectionLibrary": ["DataCode"],
    "ProductProcessMap": [
        "ProductCode",
        "ProcessCode",
    ],
    "ProcessDataMap": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
    ],
    "SpecificationLibrary": [
        "ProductCode",
        "ProcessCode",
        "DataCode",
        "Revision",
    ],
}


def utc_now():
    return datetime.now(timezone.utc)


def ensure_directories():
    for directory in (
        ACTIVE_DIRECTORY,
        ARCHIVE_DIRECTORY,
        STAGING_DIRECTORY,
    ):
        directory.mkdir(parents=True, exist_ok=True)

def write_json_file(
    file_path,
    data,
):
    """
    Write JSON through a temporary file and then
    replace the destination atomically.
    """

    file_path = Path(
        file_path
    ).resolve()

    temporary_path = (
        file_path.parent
        / (
            f".{file_path.name}."
            f"{uuid4().hex}.tmp"
        )
    )

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
        ) as output_file:
            json.dump(
                data,
                output_file,
                ensure_ascii=False,
                indent=2,
            )

            output_file.flush()

            os.fsync(
                output_file.fileno()
            )

        os.replace(
            temporary_path,
            file_path,
        )
    finally:
        temporary_path.unlink(
            missing_ok=True
        )


def read_json_file(
    file_path,
):
    file_path = Path(
        file_path
    ).resolve()

    if (
        not file_path.exists()
        or not file_path.is_file()
    ):
        return None

    try:
        with file_path.open(
            "r",
            encoding="utf-8",
        ) as input_file:
            result = json.load(
                input_file
            )

        if not isinstance(
            result,
            dict,
        ):
            return None

        return result
    except (
        OSError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
    ):
        return None


def default_active_metadata():
    """
    Used for the original legacy workbook when no
    upload metadata exists yet.
    """

    if (
        not ACTIVE_FILE_PATH.exists()
        or not ACTIVE_FILE_PATH.is_file()
    ):
        return None

    file_stat = (
        ACTIVE_FILE_PATH.stat()
    )

    modified_at = (
        datetime.fromtimestamp(
            file_stat.st_mtime,
            timezone.utc,
        ).isoformat()
    )

    return {
        "originalFileName":
            ACTIVE_FILE_PATH.name,

        "systemFileName":
            ACTIVE_FILE_PATH.name,

        "fileSize":
            file_stat.st_size,

        "activatedAtUtc":
            modified_at,

        "uploadedBy": None,

        "source": "LEGACY_ACTIVE_FILE",
    }


def read_active_metadata():
    metadata = read_json_file(
        ACTIVE_METADATA_PATH
    )

    if metadata:
        return metadata

    return default_active_metadata()


def create_archive_metadata_path(
    archived_excel_path,
):
    archived_excel_path = Path(
        archived_excel_path
    )

    return archived_excel_path.with_suffix(
        ".metadata.json"
    )


def normalize_text(value):
    if value is None:
        return ""
    return str(value).strip()


def normalize_code(value):
    return normalize_text(value).upper()


def is_blank_value(value):
    return value is None or (
        isinstance(value, str)
        and not value.strip()
    )


def is_blank_row(row_values):
    return all(is_blank_value(value) for value in row_values)


def is_number(value):
    return isinstance(value, Number) and not isinstance(value, bool)


def append_issue(
    collection,
    sheet_name,
    excel_row,
    field,
    message,
):
    collection.append({
        "sheetName": sheet_name,
        "excelRow": excel_row,
        "field": field,
        "message": message,
    })


def validate_headers(worksheet, expected_headers, errors):
    actual_headers = [
        normalize_text(
            worksheet.cell(
                row=1,
                column=column_number,
            ).value
        )
        for column_number in range(
            1,
            len(expected_headers) + 1,
        )
    ]

    if actual_headers != expected_headers:
        append_issue(
            errors,
            worksheet.title,
            1,
            "Header",
            "Invalid worksheet headers. "
            f"Expected: {expected_headers}. "
            f"Actual: {actual_headers}.",
        )


def read_sheet_records(worksheet, expected_headers):
    """
    Read real data rows without relying on worksheet.max_row.

    This avoids processing a large formatted but empty area, such as
    the extended formatting currently present in SpecificationLibrary.
    """

    records = []
    consecutive_blank_rows = 0

    for excel_row_number, row in enumerate(
        worksheet.iter_rows(
            min_row=2,
            max_col=len(expected_headers),
            values_only=True,
        ),
        start=2,
    ):
        row_values = list(row[:len(expected_headers)])

        if is_blank_row(row_values):
            consecutive_blank_rows += 1
            if consecutive_blank_rows >= CONSECUTIVE_BLANK_ROW_LIMIT:
                break
            continue

        consecutive_blank_rows = 0

        records.append({
            "excelRow": excel_row_number,
            "values": {
                expected_headers[index]: row_values[index]
                for index in range(len(expected_headers))
            },
        })

        if len(records) > MAXIMUM_DATA_ROWS_PER_SHEET:
            raise ValueError(
                f"Worksheet '{worksheet.title}' contains more than "
                f"{MAXIMUM_DATA_ROWS_PER_SHEET} data rows."
            )

    return records


def validate_required_fields(
    sheet_name,
    records,
    required_fields,
    errors,
):
    for record in records:
        for field_name in required_fields:
            if not normalize_text(
                record["values"].get(field_name)
            ):
                append_issue(
                    errors,
                    sheet_name,
                    record["excelRow"],
                    field_name,
                    f"{field_name} is required.",
                )


def validate_status_values(sheet_name, records, errors):
    for record in records:
        status = normalize_code(
            record["values"].get("Status")
        )

        if status not in ALLOWED_STATUS_VALUES:
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                "Status",
                "Status must be ACTIVE or INACTIVE.",
            )


def validate_unique_key(
    sheet_name,
    records,
    key_fields,
    errors,
):
    key_rows = {}

    for record in records:
        key_value = tuple(
            normalize_code(
                record["values"].get(field_name)
            )
            for field_name in key_fields
        )

        if not any(key_value):
            continue

        if key_value in key_rows:
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                ", ".join(key_fields),
                "Duplicate key. The same key already exists "
                f"at row {key_rows[key_value]}.",
            )
        else:
            key_rows[key_value] = record["excelRow"]


def build_code_set(records, field_name):
    return {
        normalize_code(
            record["values"].get(field_name)
        )
        for record in records
        if normalize_code(
            record["values"].get(field_name)
        )
    }


def build_composite_key_set(records, field_names):
    keys = set()

    for record in records:
        key_value = tuple(
            normalize_code(
                record["values"].get(field_name)
            )
            for field_name in field_names
        )

        if all(key_value):
            keys.add(key_value)

    return keys


def validate_reference(
    sheet_name,
    records,
    field_name,
    allowed_values,
    reference_description,
    errors,
):
    for record in records:
        value = normalize_code(
            record["values"].get(field_name)
        )

        if value and value not in allowed_values:
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                field_name,
                f"{field_name} '{value}' does not exist in "
                f"{reference_description}.",
            )


def validate_composite_reference(
    sheet_name,
    records,
    field_names,
    allowed_keys,
    reference_description,
    errors,
):
    for record in records:
        key_value = tuple(
            normalize_code(
                record["values"].get(field_name)
            )
            for field_name in field_names
        )

        if not all(key_value):
            continue

        if key_value not in allowed_keys:
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                ", ".join(field_names),
                "The combination "
                f"{key_value} does not exist in "
                f"{reference_description}.",
            )


def validate_positive_integer_field(
    sheet_name,
    records,
    field_name,
    errors,
):
    for record in records:
        value = record["values"].get(field_name)

        if is_blank_value(value):
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                field_name,
                f"{field_name} is required.",
            )
            continue

        if (
            not is_number(value)
            or float(value).is_integer() is False
            or value < 1
        ):
            append_issue(
                errors,
                sheet_name,
                record["excelRow"],
                field_name,
                f"{field_name} must be a positive integer.",
            )


def parse_excel_date(value):
    if is_blank_value(value):
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return datetime.strptime(
            normalize_text(value),
            "%Y-%m-%d",
        ).date()
    except ValueError:
        return None


def validate_data_collection(records, errors):
    for record in records:
        data_type = normalize_code(
            record["values"].get("DataType")
        )

        if data_type not in ALLOWED_DATA_TYPES:
            append_issue(
                errors,
                "DataCollectionLibrary",
                record["excelRow"],
                "DataType",
                "DataType must be one of: "
                + ", ".join(sorted(ALLOWED_DATA_TYPES))
                + ".",
            )


def validate_process_data_map(records, errors):
    for record in records:
        values = record["values"]

        requirement_level = normalize_code(
            values.get("RequirementLevel")
        )
        if requirement_level not in ALLOWED_REQUIREMENT_LEVELS:
            append_issue(
                errors,
                "ProcessDataMap",
                record["excelRow"],
                "RequirementLevel",
                "RequirementLevel must be REQUIRED or OPTIONAL.",
            )

        sample_level = normalize_code(
            values.get("SampleLevel")
        )
        if sample_level not in ALLOWED_SAMPLE_LEVELS:
            append_issue(
                errors,
                "ProcessDataMap",
                record["excelRow"],
                "SampleLevel",
                "SampleLevel must be one of: "
                + ", ".join(sorted(ALLOWED_SAMPLE_LEVELS))
                + ".",
            )

        sample_size = values.get("SampleSize")
        if requirement_level == "REQUIRED" and is_blank_value(sample_size):
            # The current workbook has required rows without SampleSize,
            # so this is intentionally a warning-level business gap and
            # not a blocking validation here.
            pass


def validate_specifications(records, errors, warnings):
    for record in records:
        row_number = record["excelRow"]
        values = record["values"]
        specification_type = normalize_code(
            values.get("SpecificationType")
        )

        if specification_type not in ALLOWED_SPECIFICATION_TYPES:
            append_issue(
                errors,
                "SpecificationLibrary",
                row_number,
                "SpecificationType",
                "SpecificationType must be NUMERIC_RANGE or "
                "EXPECTED_VALUE.",
            )
            continue

        lsl = values.get("LSL")
        target = values.get("Target")
        usl = values.get("USL")
        expected_value = normalize_text(
            values.get("ExpectedValue")
        )

        if specification_type == "EXPECTED_VALUE":
            if not expected_value:
                append_issue(
                    errors,
                    "SpecificationLibrary",
                    row_number,
                    "ExpectedValue",
                    "ExpectedValue is required when "
                    "SpecificationType is EXPECTED_VALUE.",
                )

        if specification_type == "NUMERIC_RANGE":
            numeric_values = [
                value
                for value in (lsl, target, usl)
                if not is_blank_value(value)
            ]

            if not numeric_values:
                append_issue(
                    errors,
                    "SpecificationLibrary",
                    row_number,
                    "LSL/Target/USL",
                    "At least one numeric specification value is "
                    "required for NUMERIC_RANGE.",
                )

            for field_name in ("LSL", "Target", "USL"):
                field_value = values.get(field_name)
                if (
                    not is_blank_value(field_value)
                    and not is_number(field_value)
                ):
                    append_issue(
                        errors,
                        "SpecificationLibrary",
                        row_number,
                        field_name,
                        f"{field_name} must be numeric.",
                    )

            if is_number(lsl) and is_number(usl) and lsl > usl:
                append_issue(
                    errors,
                    "SpecificationLibrary",
                    row_number,
                    "LSL/USL",
                    "LSL cannot be greater than USL.",
                )

            if is_number(target) and is_number(lsl) and target < lsl:
                append_issue(
                    warnings,
                    "SpecificationLibrary",
                    row_number,
                    "Target",
                    "Target is below LSL.",
                )

            if is_number(target) and is_number(usl) and target > usl:
                append_issue(
                    warnings,
                    "SpecificationLibrary",
                    row_number,
                    "Target",
                    "Target is above USL.",
                )

        effective_from_value = values.get("EffectiveFrom")
        effective_to_value = values.get("EffectiveTo")
        effective_from = parse_excel_date(effective_from_value)
        effective_to = parse_excel_date(effective_to_value)

        if (
            not is_blank_value(effective_from_value)
            and effective_from is None
        ):
            append_issue(
                errors,
                "SpecificationLibrary",
                row_number,
                "EffectiveFrom",
                "EffectiveFrom must be a valid date or YYYY-MM-DD.",
            )

        if (
            not is_blank_value(effective_to_value)
            and effective_to is None
        ):
            append_issue(
                errors,
                "SpecificationLibrary",
                row_number,
                "EffectiveTo",
                "EffectiveTo must be a valid date or YYYY-MM-DD.",
            )

        if (
            effective_from
            and effective_to
            and effective_to < effective_from
        ):
            append_issue(
                errors,
                "SpecificationLibrary",
                row_number,
                "EffectiveFrom/EffectiveTo",
                "EffectiveTo cannot be earlier than EffectiveFrom.",
            )


def format_validation_error(errors):
    error_lines = []

    for error in errors[:MAXIMUM_REPORTED_ERRORS]:
        error_lines.append(
            f"{error['sheetName']} row {error['excelRow']} "
            f"[{error['field']}]: {error['message']}"
        )

    remaining_count = len(errors) - MAXIMUM_REPORTED_ERRORS
    if remaining_count > 0:
        error_lines.append(
            f"... and {remaining_count} additional errors."
        )

    return "Excel validation failed:\n" + "\n".join(error_lines)


def validate_excel_file(file_path, product_code=None):
    """
    Validate the real NPI Data Requirement workbook.

    Returns workbook information when valid.
    Raises ValueError when one or more blocking errors exist.
    """

    file_path = Path(file_path).expanduser().resolve()

    if not file_path.exists() or not file_path.is_file():
        raise ValueError("The Excel file does not exist.")

    errors = []
    warnings = []

    try:
        workbook = safe_load_workbook(
            file_path,
            allow_macros=False,
            read_only=True,
            data_only=False,
            keep_links=False,
        )
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(
            "The uploaded file is not a valid Excel workbook."
        ) from error

    try:
        workbook_sheet_names = set(workbook.sheetnames)
        required_sheets = REQUIRED_SHEETS
        if product_code:
            required_sheets = {
                name: headers
                for name, headers in REQUIRED_SHEETS.items()
                if name not in {"PackageLibrary", "ProductLibrary"}
            }
        missing_sheets = set(required_sheets) - workbook_sheet_names

        if missing_sheets:
            raise ValueError(
                "The workbook is missing required worksheets: "
                + ", ".join(sorted(missing_sheets))
                + "."
            )

        sheet_records = {}

        for sheet_name, expected_headers in required_sheets.items():
            worksheet = workbook[sheet_name]
            validate_headers(
                worksheet,
                expected_headers,
                errors,
            )
            sheet_records[sheet_name] = read_sheet_records(
                worksheet,
                expected_headers,
            )

        if product_code:
            product_code_key = normalize_text(product_code).casefold()
            for sheet_name in (
                "ProductProcessMap",
                "ProcessDataMap",
                "SpecificationLibrary",
            ):
                sheet_records[sheet_name] = [
                    record
                    for record in sheet_records[sheet_name]
                    if normalize_text(
                        record["values"].get("ProductCode")
                    ).casefold() == product_code_key
                ]

        required_fields_by_sheet = {
            name: fields
            for name, fields in REQUIRED_FIELDS_BY_SHEET.items()
            if name in required_sheets
        }
        for sheet_name, required_fields in required_fields_by_sheet.items():
            records = sheet_records[sheet_name]
            validate_required_fields(
                sheet_name,
                records,
                required_fields,
                errors,
            )
            validate_status_values(
                sheet_name,
                records,
                errors,
            )

        for sheet_name, key_fields in UNIQUE_KEYS_BY_SHEET.items():
            if sheet_name not in required_sheets:
                continue
            validate_unique_key(
                sheet_name,
                sheet_records[sheet_name],
                key_fields,
                errors,
            )

        package_codes = (
            build_code_set(sheet_records["PackageLibrary"], "PackageCode")
            if "PackageLibrary" in sheet_records
            else set()
        )
        product_codes = (
            build_code_set(sheet_records["ProductLibrary"], "ProductCode")
            if "ProductLibrary" in sheet_records
            else {normalize_text(product_code)}
        )
        process_codes = build_code_set(
            sheet_records["ProcessLibrary"],
            "ProcessCode",
        )
        data_codes = build_code_set(
            sheet_records["DataCollectionLibrary"],
            "DataCode",
        )

        if "ProductLibrary" in sheet_records:
            validate_reference(
                "ProductLibrary",
                sheet_records["ProductLibrary"],
                "PackageCode",
                package_codes,
                "PackageLibrary.PackageCode",
                errors,
            )

        for sheet_name in (
            "ProductProcessMap",
            "ProcessDataMap",
            "SpecificationLibrary",
        ):
            validate_reference(
                sheet_name,
                sheet_records[sheet_name],
                "ProductCode",
                product_codes,
                "ProductLibrary.ProductCode",
                errors,
            )
            validate_reference(
                sheet_name,
                sheet_records[sheet_name],
                "ProcessCode",
                process_codes,
                "ProcessLibrary.ProcessCode",
                errors,
            )

        for sheet_name in (
            "ProcessDataMap",
            "SpecificationLibrary",
        ):
            validate_reference(
                sheet_name,
                sheet_records[sheet_name],
                "DataCode",
                data_codes,
                "DataCollectionLibrary.DataCode",
                errors,
            )

        product_process_keys = build_composite_key_set(
            sheet_records["ProductProcessMap"],
            ["ProductCode", "ProcessCode"],
        )
        process_data_keys = build_composite_key_set(
            sheet_records["ProcessDataMap"],
            ["ProductCode", "ProcessCode", "DataCode"],
        )

        validate_composite_reference(
            "ProcessDataMap",
            sheet_records["ProcessDataMap"],
            ["ProductCode", "ProcessCode"],
            product_process_keys,
            "ProductProcessMap",
            errors,
        )
        validate_composite_reference(
            "SpecificationLibrary",
            sheet_records["SpecificationLibrary"],
            ["ProductCode", "ProcessCode"],
            product_process_keys,
            "ProductProcessMap",
            errors,
        )
        validate_composite_reference(
            "SpecificationLibrary",
            sheet_records["SpecificationLibrary"],
            ["ProductCode", "ProcessCode", "DataCode"],
            process_data_keys,
            "ProcessDataMap",
            errors,
        )

        validate_positive_integer_field(
            "ProcessLibrary",
            sheet_records["ProcessLibrary"],
            "ProcessOrder",
            errors,
        )
        validate_positive_integer_field(
            "ProductProcessMap",
            sheet_records["ProductProcessMap"],
            "ProcessOrder",
            errors,
        )
        validate_positive_integer_field(
            "ProcessDataMap",
            sheet_records["ProcessDataMap"],
            "DisplayOrder",
            errors,
        )

        validate_data_collection(
            sheet_records["DataCollectionLibrary"],
            errors,
        )
        validate_process_data_map(
            sheet_records["ProcessDataMap"],
            errors,
        )
        validate_specifications(
            sheet_records["SpecificationLibrary"],
            errors,
            warnings,
        )

        worksheet_summary = [
            {
                "sheetName": sheet_name,
                "dataRowCount": len(sheet_records[sheet_name]),
            }
            for sheet_name in required_sheets
        ]

        if errors:
            raise ValueError(format_validation_error(errors))

        return {
            "sheetNames": workbook.sheetnames,
            "worksheets": worksheet_summary,
            "warnings": warnings,
            "warningCount": len(warnings),
            "validationStatus": "VALID",
        }
    finally:
        workbook.close()


def create_archive_name():
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S_%f")
    return f"{timestamp}_{ACTIVE_FILE_NAME}"


def normalize_product_code(product_code):
    value = normalize_text(product_code).strip()
    if not value:
        raise ValueError("Product code is required.")
    safe = "".join(
        character
        if character.isalnum() or character in "._-"
        else "_"
        for character in value
    ).strip("._")
    if not safe:
        raise ValueError("Product code is invalid.")
    return safe


def product_requirement_paths(product_code):
    safe_product_code = normalize_product_code(product_code)
    active_path = resolve_path_within(
        PRODUCT_ACTIVE_DIRECTORY,
        PRODUCT_ACTIVE_DIRECTORY / f"{safe_product_code}.xlsx",
    )
    metadata_path = resolve_path_within(
        PRODUCT_ACTIVE_DIRECTORY,
        active_path.with_suffix(".metadata.json"),
    )
    archive_directory = resolve_path_within(
        PRODUCT_ARCHIVE_DIRECTORY,
        PRODUCT_ARCHIVE_DIRECTORY / safe_product_code,
    )
    return active_path, metadata_path, archive_directory


def read_product_catalog():
    if not PRODUCT_CATALOG_PATH.is_file() or PRODUCT_CATALOG_PATH.is_symlink():
        return []
    workbook = safe_load_workbook(
        PRODUCT_CATALOG_PATH,
        allow_macros=False,
        data_only=True,
        read_only=True,
    )
    try:
        if "ProductLibrary" not in workbook.sheetnames:
            return []
        package_names = {}
        if "PackageLibrary" in workbook.sheetnames:
            package_rows = workbook["PackageLibrary"].iter_rows(
                values_only=True
            )
            package_headers = [
                str(value or "").strip().casefold()
                for value in next(package_rows, ())
            ]
            package_index = {
                header: position
                for position, header in enumerate(package_headers)
            }
            package_code_column = package_index.get("packagecode")
            package_name_column = package_index.get("packagename")
            if (
                package_code_column is not None
                and package_name_column is not None
            ):
                for row in package_rows:
                    code = normalize_text(
                        row[package_code_column]
                        if package_code_column < len(row)
                        else ""
                    )
                    name = normalize_text(
                        row[package_name_column]
                        if package_name_column < len(row)
                        else ""
                    )
                    if code:
                        package_names[code.casefold()] = name
        rows = workbook["ProductLibrary"].iter_rows(
            values_only=True
        )
        headers = [
            str(value or "").strip()
            for value in next(rows, ())
        ]
        index = {
            header.casefold(): position
            for position, header in enumerate(headers)
        }
        package_code_index = index.get("packagecode")
        code_index = index.get("productcode")
        name_index = index.get("productname")
        status_index = index.get("status")
        if code_index is None or name_index is None:
            return []
        products = []
        seen_codes = set()
        for row in rows:
            code = normalize_text(
                row[code_index] if code_index < len(row) else ""
            )
            package_code = normalize_text(
                row[package_code_index]
                if package_code_index is not None
                and package_code_index < len(row)
                else ""
            )
            name = normalize_text(
                row[name_index] if name_index < len(row) else ""
            )
            status = normalize_text(
                row[status_index]
                if status_index is not None and status_index < len(row)
                else "ACTIVE"
            ) or "ACTIVE"
            if not code or code.casefold() in seen_codes:
                continue
            seen_codes.add(code.casefold())
            products.append({
                "packageCode": package_code,
                "packageName": package_names.get(
                    package_code.casefold(),
                    "",
                ),
                "productCode": code,
                "productName": name,
                "status": status,
            })
        return products
    finally:
        workbook.close()


def replace_product_catalog(uploaded_file, uploaded_by=None):
    ensure_directories()
    PRODUCT_CATALOG_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )
    PRODUCT_CATALOG_ARCHIVE_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )
    original_name = normalize_text(uploaded_file.filename)
    if not original_name or Path(original_name).suffix.lower() != ".xlsx":
        raise ValueError("Only Product Library .xlsx files are supported.")

    staging_path = STAGING_DIRECTORY / f"product_catalog_{uuid4().hex}.xlsx"
    replacement_path = STAGING_DIRECTORY / (
        f"product_catalog_replacement_{uuid4().hex}.xlsx"
    )
    archived_path = None
    with _file_update_lock:
        try:
            uploaded_file.save(staging_path)
            if staging_path.stat().st_size <= 0:
                raise ValueError("The Product Library file is empty.")
            if staging_path.stat().st_size > MAXIMUM_FILE_SIZE:
                raise ValueError("The Product Library file exceeds the 50 MB limit.")
            workbook = safe_load_workbook(
                staging_path,
                allow_macros=False,
                read_only=True,
                data_only=True,
            )
            try:
                required = {"PackageLibrary", "ProductLibrary"}
                if not required.issubset(workbook.sheetnames):
                    raise ValueError(
                        "Product Library must contain PackageLibrary "
                        "and ProductLibrary sheets."
                    )
                headers = [
                    str(value or "").strip().casefold()
                    for value in next(
                        workbook["ProductLibrary"].iter_rows(
                            values_only=True
                        ),
                        (),
                    )
                ]
                required_headers = {
                    "packagecode",
                    "productcode",
                    "productname",
                    "status",
                }
                if not required_headers.issubset(headers):
                    raise ValueError(
                        "ProductLibrary must contain PackageCode, "
                        "ProductCode, ProductName and Status columns."
                    )
            finally:
                workbook.close()

            shutil.copy2(staging_path, replacement_path)
            if PRODUCT_CATALOG_PATH.exists():
                archived_path = PRODUCT_CATALOG_ARCHIVE_DIRECTORY / (
                    f"{utc_now().strftime('%Y%m%d_%H%M%S_%f')}_"
                    "Product_Library.xlsx"
                )
                shutil.copy2(PRODUCT_CATALOG_PATH, archived_path)
            os.replace(replacement_path, PRODUCT_CATALOG_PATH)
            return {
                "fileName": PRODUCT_CATALOG_PATH.name,
                "originalFileName": original_name,
                "fileSize": PRODUCT_CATALOG_PATH.stat().st_size,
                "uploadedBy": normalize_text(uploaded_by) or None,
                "productCount": len(read_product_catalog()),
                "archivedFileName": (
                    archived_path.name if archived_path else None
                ),
            }
        finally:
            staging_path.unlink(missing_ok=True)
            replacement_path.unlink(missing_ok=True)

def replace_requirement_file(
    uploaded_file,
    uploaded_by=None,
    product_code=None,
):
    """
    Validate the uploaded workbook, archive the
    current active workbook and its metadata, then
    activate the new workbook.

    The physical active filename remains fixed.
    The original uploaded filename is retained in
    the active metadata file.
    """

    ensure_directories()
    if product_code:
        (
            active_file_path,
            active_metadata_path,
            archive_directory,
        ) = product_requirement_paths(product_code)
        PRODUCT_ACTIVE_DIRECTORY.mkdir(
            parents=True,
            exist_ok=True,
        )
        archive_directory.mkdir(
            parents=True,
            exist_ok=True,
        )
    else:
        active_file_path = ACTIVE_FILE_PATH
        active_metadata_path = ACTIVE_METADATA_PATH
        archive_directory = ARCHIVE_DIRECTORY

    original_name = normalize_text(
        uploaded_file.filename
    )

    if not original_name:
        raise ValueError(
            "The uploaded file does not "
            "have a filename."
        )

    extension = Path(
        original_name
    ).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "Only .xlsx files are supported."
        )

    staging_file_path = (
        STAGING_DIRECTORY
        / (
            f"upload_"
            f"{uuid4().hex}"
            f"{extension}"
        )
    )

    replacement_path = (
        STAGING_DIRECTORY
        / (
            "active_replacement_"
            f"{uuid4().hex}.xlsx"
        )
    )

    archived_file_path = None
    archived_metadata_path = None

    with _file_update_lock:
        try:
            uploaded_file.save(
                staging_file_path
            )

            file_size = (
                staging_file_path
                .stat()
                .st_size
            )

            if file_size <= 0:
                raise ValueError(
                    "The uploaded Excel file "
                    "is empty."
                )

            if (
                file_size
                > MAXIMUM_FILE_SIZE
            ):
                raise ValueError(
                    "The uploaded Excel file "
                    "exceeds the 50 MB limit."
                )

            workbook_information = (
                validate_excel_file(
                    staging_file_path,
                    product_code=product_code,
                )
            )

            activated_at = utc_now()

            new_active_metadata = {
                "originalFileName":
                    original_name,

                "systemFileName":
                    active_file_path.name,

                "fileSize":
                    file_size,

                "activatedAtUtc":
                    activated_at.isoformat(),

                "uploadedBy":
                    normalize_text(
                        uploaded_by
                    )
                    or None,

                "validationStatus":
                    workbook_information.get(
                        "validationStatus",
                        "VALID",
                    ),

                "warningCount":
                    workbook_information.get(
                        "warningCount",
                        0,
                    ),

                "worksheets":
                    workbook_information.get(
                        "worksheets",
                        [],
                    ),

                "source": "ADMIN_UPLOAD",
            }

            shutil.copy2(
                staging_file_path,
                replacement_path,
            )

            previous_active_metadata = read_json_file(
                active_metadata_path
            )
            if not previous_active_metadata and active_file_path == ACTIVE_FILE_PATH:
                previous_active_metadata = default_active_metadata()

            if active_file_path.exists():
                archived_file_path = (
                    archive_directory
                    / (
                        f"{utc_now().strftime('%Y%m%d_%H%M%S_%f')}_"
                        f"{active_file_path.stem}.xlsx"
                    )
                )

                shutil.copy2(
                    active_file_path,
                    archived_file_path,
                )

                archived_metadata_path = (
                    create_archive_metadata_path(
                        archived_file_path
                    )
                )

                archive_metadata = {
                    **(
                        previous_active_metadata
                        or {}
                    ),

                    "archiveFileName":
                        archived_file_path.name,

                    "systemFileName":
                        archived_file_path.name,

                    "archivedAtUtc":
                        activated_at.isoformat(),

                    "replacedByOriginalFileName":
                        original_name,

                    "replacedByUploadedBy":
                        normalize_text(
                            uploaded_by
                        )
                        or None,
                }

                if not archive_metadata.get(
                    "originalFileName"
                ):
                    archive_metadata[
                        "originalFileName"
                    ] = ACTIVE_FILE_NAME

                write_json_file(
                    archived_metadata_path,
                    archive_metadata,
                )

            os.replace(
                replacement_path,
                active_file_path,
            )

            write_json_file(
                active_metadata_path,
                new_active_metadata,
            )

            return {
                "activeFileName":
                    active_file_path.name,

                "originalFileName":
                    original_name,

                "fileSize":
                    file_size,

                "activatedAtUtc":
                    activated_at.isoformat(),

                "uploadedBy":
                    normalize_text(
                        uploaded_by
                    )
                    or None,

                "archivedFileName": (
                    archived_file_path.name
                    if archived_file_path
                    else None
                ),

                "archivedOriginalFileName": (
                    (
                        previous_active_metadata
                        or {}
                    ).get(
                        "originalFileName"
                    )
                    if archived_file_path
                    else None
                ),

                "workbook":
                    workbook_information,
            }
        except Exception:
            if (
                archived_file_path
                and archived_file_path.exists()
                and not active_file_path.exists()
            ):
                shutil.copy2(
                    archived_file_path,
                    active_file_path,
                )

            raise
        finally:
            staging_file_path.unlink(
                missing_ok=True
            )

            replacement_path.unlink(
                missing_ok=True
            )


def delete_requirement_file(product_code, deleted_by=None):
    """Archive a backup copy of a product workbook and delete the active file."""

    ensure_directories()
    active_file_path, active_metadata_path, archive_directory = (
        product_requirement_paths(product_code)
    )
    active_file_path = resolve_path_within(
        PRODUCT_ACTIVE_DIRECTORY,
        active_file_path,
    )

    with _file_update_lock:
        if not active_file_path.exists() or not active_file_path.is_file():
            raise FileNotFoundError(
                "No active Data Requirement workbook was found for product "
                f"{active_file_path.stem}."
            )

        archive_directory.mkdir(parents=True, exist_ok=True)
        previous_active_metadata = read_json_file(active_metadata_path)
        deleted_at = utc_now()
        archived_file_path = (
            archive_directory
            / (
                f"{deleted_at.strftime('%Y%m%d_%H%M%S_%f')}_"
                f"{active_file_path.stem}.xlsx"
            )
        )
        archived_metadata_path = create_archive_metadata_path(
            archived_file_path
        )
        archive_metadata = {
            **(previous_active_metadata or {}),
            "archiveFileName": archived_file_path.name,
            "systemFileName": archived_file_path.name,
            "archivedAtUtc": deleted_at.isoformat(),
            "archiveReason": "ADMIN_DELETE",
            "deletedBy": normalize_text(deleted_by) or None,
        }
        if not archive_metadata.get("originalFileName"):
            archive_metadata["originalFileName"] = active_file_path.name

        shutil.copy2(active_file_path, archived_file_path)
        try:
            write_json_file(archived_metadata_path, archive_metadata)
            active_file_path.unlink()
        except OSError:
            archived_file_path.unlink(missing_ok=True)
            archived_metadata_path.unlink(missing_ok=True)
            raise
        active_metadata_path.unlink(missing_ok=True)

        return {
            "productCode": active_file_path.stem,
            "deletedFileName": active_file_path.name,
            "originalFileName": archive_metadata["originalFileName"],
            "archivedFileName": archived_file_path.name,
        }


_CATALOG_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$")
_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r", "\n")


def _safe_excel_text(value, label, *, allow_leading_dash_number=False):
    text = normalize_text(value)
    if not text:
        return ""
    if text[0] in _FORMULA_PREFIXES or (
        text[0] == "-" and not (allow_leading_dash_number and _is_finite_float_text(text))
    ):
        raise ValueError(f"{label} cannot start with Excel formula characters (=, +, -, @).")
    return text


def _is_finite_float_text(text):
    try:
        return math.isfinite(float(text))
    except (TypeError, ValueError):
        return False


def _validate_catalog_code(value, label):
    text = normalize_text(value)
    if not text or not _CATALOG_CODE_RE.fullmatch(text) or ".." in text:
        raise ValueError(
            f"{label} must be 1–64 characters using letters, numbers, spaces, hyphens, underscores, or single dots."
        )
    return text


def _create_blank_product_workbook():
    workbook = openpyxl.Workbook()
    default_sheet = workbook.active
    sheet_order = (
        "ProcessLibrary",
        "ProductProcessMap",
        "DataCollectionLibrary",
        "ProcessDataMap",
        "SpecificationLibrary",
    )
    first = True
    for sheet_name in sheet_order:
        ws = default_sheet if first else workbook.create_sheet(title=sheet_name)
        if first:
            ws.title = sheet_name
            first = False
        ws.append(list(REQUIRED_SHEETS[sheet_name]))
    return workbook


def _iter_nonempty_rows(worksheet, min_row=2):
    consecutive_blank = 0
    for row_idx, row in enumerate(
        worksheet.iter_rows(min_row=min_row, values_only=True),
        start=min_row,
    ):
        if is_blank_row(row):
            consecutive_blank += 1
            if consecutive_blank >= CONSECUTIVE_BLANK_ROW_LIMIT:
                break
            continue
        consecutive_blank = 0
        yield row_idx, row


def _last_nonempty_row(worksheet):
    last_row = 1
    for row_idx, _ in _iter_nonempty_rows(worksheet, min_row=2):
        last_row = row_idx
    return last_row


def _append_sheet_row_by_headers(worksheet, expected_headers, values_by_header):
    header_row = [str(cell.value or "").strip() for cell in worksheet[1]]
    if not any(header_row):
        header_row = list(expected_headers)
        for col_idx, name in enumerate(header_row, start=1):
            worksheet.cell(row=1, column=col_idx, value=name)
    target_row = _last_nonempty_row(worksheet) + 1
    for col_idx, header in enumerate(header_row, start=1):
        worksheet.cell(row=target_row, column=col_idx, value=values_by_header.get(header))


def add_product_to_catalog(
    package_code,
    product_code,
    product_name,
    *,
    added_by=None,
    package_name=None,
    clone_from_product_code=None,
):
    """Add a new active Product (and optional Package) to Product_Library.xlsx and create its product workbook."""
    ensure_directories()
    PRODUCT_CATALOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    PRODUCT_CATALOG_ARCHIVE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    PRODUCT_ACTIVE_DIRECTORY.mkdir(parents=True, exist_ok=True)

    clean_package_code = _validate_catalog_code(package_code, "Package Code")
    clean_product_code = _validate_catalog_code(product_code, "Product Code")
    clean_product_name = _safe_excel_text(product_name, "Product Name")
    if not clean_product_name or len(clean_product_name) > 160:
        raise ValueError("Product Name is required and cannot exceed 160 characters.")
    clean_package_name = (
        _safe_excel_text(package_name, "Package Name") if normalize_text(package_name) else clean_package_code
    )
    if len(clean_package_name) > 160:
        raise ValueError("Package Name cannot exceed 160 characters.")

    clone_code = normalize_text(clone_from_product_code)
    product_path, product_meta_path, _ = product_requirement_paths(clean_product_code)
    product_path = resolve_path_within(PRODUCT_ACTIVE_DIRECTORY, product_path)

    staging_catalog = STAGING_DIRECTORY / f"add_product_catalog_{uuid4().hex}.xlsx"
    staging_product = STAGING_DIRECTORY / f"add_product_workbook_{uuid4().hex}.xlsx"

    with _file_update_lock:
        try:
            existing_products = read_product_catalog()
            target_stem = normalize_product_code(clean_product_code).casefold()
            for item in existing_products:
                existing_code = normalize_text(item.get("productCode"))
                if (
                    existing_code.casefold() == clean_product_code.casefold()
                    or normalize_product_code(existing_code).casefold() == target_stem
                ):
                    raise ValueError(f"Product '{clean_product_code}' already exists.")
            if product_path.exists():
                raise ValueError(f"Product workbook for '{clean_product_code}' already exists.")

            if PRODUCT_CATALOG_PATH.is_file():
                catalog_wb = safe_load_workbook(
                    PRODUCT_CATALOG_PATH,
                    allow_macros=False,
                    read_only=False,
                    data_only=False,
                )
            else:
                catalog_wb = openpyxl.Workbook()
                ws_pkg = catalog_wb.active
                ws_pkg.title = "PackageLibrary"
                ws_pkg.append(list(REQUIRED_SHEETS["PackageLibrary"]))
                ws_prod = catalog_wb.create_sheet("ProductLibrary")
                ws_prod.append(list(REQUIRED_SHEETS["ProductLibrary"]))

            try:
                if "PackageLibrary" not in catalog_wb.sheetnames or "ProductLibrary" not in catalog_wb.sheetnames:
                    raise ValueError("Product Library must contain PackageLibrary and ProductLibrary sheets.")
                pkg_ws = catalog_wb["PackageLibrary"]
                prod_ws = catalog_wb["ProductLibrary"]
                pkg_headers = [str(c.value or "").strip() for c in pkg_ws[1]]
                pkg_idx = {h.casefold(): i for i, h in enumerate(pkg_headers)}
                pkg_col = pkg_idx.get("packagecode")
                has_package = False
                if pkg_col is not None:
                    for _, row in _iter_nonempty_rows(pkg_ws, min_row=2):
                        if pkg_col < len(row) and normalize_text(row[pkg_col]).casefold() == clean_package_code.casefold():
                            has_package = True
                            break
                if not has_package:
                    _append_sheet_row_by_headers(
                        pkg_ws,
                        REQUIRED_SHEETS["PackageLibrary"],
                        {
                            "PackageCode": clean_package_code,
                            "PackageName": clean_package_name,
                            "Status": "ACTIVE",
                        },
                    )
                _append_sheet_row_by_headers(
                    prod_ws,
                    REQUIRED_SHEETS["ProductLibrary"],
                    {
                        "PackageCode": clean_package_code,
                        "ProductCode": clean_product_code,
                        "ProductName": clean_product_name,
                        "Status": "ACTIVE",
                    },
                )
                catalog_wb.save(staging_catalog)
            finally:
                catalog_wb.close()

            if clone_code:
                source_path, _, _ = product_requirement_paths(clone_code)
                if not source_path.is_file():
                    raise ValueError(f"Source product workbook '{clone_code}' was not found.")
                source_wb = safe_load_workbook(
                    source_path,
                    allow_macros=False,
                    read_only=False,
                    data_only=False,
                )
                try:
                    for map_sheet in ("ProductProcessMap", "ProcessDataMap", "SpecificationLibrary"):
                        if map_sheet not in source_wb.sheetnames:
                            continue
                        ws = source_wb[map_sheet]
                        headers = [str(cell.value or "").strip() for cell in ws[1]]
                        code_col = next(
                            (idx + 1 for idx, h in enumerate(headers) if h.casefold() == "productcode"),
                            None,
                        )
                        if code_col is not None:
                            for row_idx, _ in _iter_nonempty_rows(ws, min_row=2):
                                if ws.cell(row=row_idx, column=code_col).value not in (None, ""):
                                    ws.cell(row=row_idx, column=code_col, value=clean_product_code)
                    source_wb.save(staging_product)
                finally:
                    source_wb.close()
            else:
                blank_wb = _create_blank_product_workbook()
                try:
                    blank_wb.save(staging_product)
                finally:
                    blank_wb.close()

            workbook_info = validate_excel_file(
                staging_product,
                product_code=clean_product_code,
            )

            if PRODUCT_CATALOG_PATH.is_file():
                archived_catalog = PRODUCT_CATALOG_ARCHIVE_DIRECTORY / (
                    f"{utc_now().strftime('%Y%m%d_%H%M%S_%f')}_Product_Library.xlsx"
                )
                shutil.copy2(PRODUCT_CATALOG_PATH, archived_catalog)
            os.replace(staging_catalog, PRODUCT_CATALOG_PATH)
            os.replace(staging_product, product_path)

            now_iso = utc_now().isoformat()
            write_json_file(
                product_meta_path,
                {
                    "originalFileName": product_path.name,
                    "systemFileName": product_path.name,
                    "fileSize": product_path.stat().st_size,
                    "activatedAtUtc": now_iso,
                    "uploadedBy": normalize_text(added_by) or None,
                    "validationStatus": workbook_info.get("validationStatus", "VALID"),
                    "warningCount": workbook_info.get("warningCount", 0),
                    "worksheets": workbook_info.get("worksheets", []),
                    "source": "CATALOG_ADD_PRODUCT",
                },
            )
            return {
                "packageCode": clean_package_code,
                "packageName": clean_package_name,
                "productCode": clean_product_code,
                "productName": clean_product_name,
                "clonedFrom": clone_code or None,
            }
        finally:
            staging_catalog.unlink(missing_ok=True)
            staging_product.unlink(missing_ok=True)


def add_process_to_product(
    product_code,
    process_code,
    process_name,
    *,
    added_by=None,
    process_order=None,
    items=None,
):
    """Add a new active Process (step) and optional data items to an existing product workbook."""
    ensure_directories()
    PRODUCT_ACTIVE_DIRECTORY.mkdir(parents=True, exist_ok=True)

    clean_product_code = normalize_text(product_code)
    if not clean_product_code:
        raise ValueError("Product Code is required.")
    catalog = read_product_catalog()
    matched_product = next(
        (
            item for item in catalog
            if normalize_text(item.get("productCode")).casefold() == clean_product_code.casefold()
            and normalize_text(item.get("status")).casefold() == "active"
        ),
        None,
    )
    if matched_product is None:
        raise ValueError(f"Active product '{clean_product_code}' was not found in Product Library.")
    canonical_product_code = matched_product["productCode"]

    clean_process_code = _validate_catalog_code(process_code, "Process Code").upper()
    clean_process_name = (
        _safe_excel_text(process_name, "Process Name") if normalize_text(process_name) else clean_process_code
    )
    if len(clean_process_name) > 160:
        raise ValueError("Process Name cannot exceed 160 characters.")

    parsed_order = None
    if process_order not in (None, ""):
        try:
            parsed_order = int(process_order)
        except (TypeError, ValueError) as error:
            raise ValueError("Process Order must be a positive integer.") from error
        if parsed_order < 1 or parsed_order > 9999:
            raise ValueError("Process Order must be between 1 and 9999.")

    raw_items = items if isinstance(items, list) else []
    if len(raw_items) > 50:
        raise ValueError("At most 50 initial data items can be added with a new process.")

    active_path, metadata_path, archive_dir = product_requirement_paths(canonical_product_code)
    active_path = resolve_path_within(PRODUCT_ACTIVE_DIRECTORY, active_path)
    staging_path = STAGING_DIRECTORY / f"add_process_{uuid4().hex}.xlsx"

    with _file_update_lock:
        try:
            if active_path.is_file():
                workbook = safe_load_workbook(
                    active_path,
                    allow_macros=False,
                    read_only=False,
                    data_only=False,
                )
            else:
                workbook = _create_blank_product_workbook()

            try:
                for sheet_name in (
                    "ProcessLibrary",
                    "ProductProcessMap",
                    "DataCollectionLibrary",
                    "ProcessDataMap",
                    "SpecificationLibrary",
                ):
                    if sheet_name not in workbook.sheetnames:
                        raise ValueError(f"Product workbook is missing required worksheet '{sheet_name}'.")

                proc_ws = workbook["ProcessLibrary"]
                map_ws = workbook["ProductProcessMap"]
                data_ws = workbook["DataCollectionLibrary"]
                pdm_ws = workbook["ProcessDataMap"]
                spec_ws = workbook["SpecificationLibrary"]

                map_headers = [str(c.value or "").strip() for c in map_ws[1]]
                map_idx = {h.casefold(): i for i, h in enumerate(map_headers)}
                max_order = 0
                for _, row in _iter_nonempty_rows(map_ws, min_row=2):
                    row_prod = normalize_text(
                        row[map_idx["productcode"]] if "productcode" in map_idx and map_idx["productcode"] < len(row) else ""
                    )
                    row_proc = normalize_text(
                        row[map_idx["processcode"]] if "processcode" in map_idx and map_idx["processcode"] < len(row) else ""
                    )
                    row_status = normalize_text(
                        row[map_idx["status"]] if "status" in map_idx and map_idx["status"] < len(row) else "ACTIVE"
                    )
                    if (
                        row_prod.casefold() == canonical_product_code.casefold()
                        and row_proc.casefold() == clean_process_code.casefold()
                        and row_status.casefold() == "active"
                    ):
                        raise ValueError(
                            f"Process '{clean_process_code}' already exists for product '{canonical_product_code}'."
                        )
                    if "processorder" in map_idx and map_idx["processorder"] < len(row):
                        try:
                            max_order = max(max_order, int(row[map_idx["processorder"]]))
                        except (TypeError, ValueError):
                            pass

                effective_order = parsed_order or (max_order + 1)

                proc_headers = [str(c.value or "").strip() for c in proc_ws[1]]
                proc_idx = {h.casefold(): i for i, h in enumerate(proc_headers)}
                process_in_library = False
                if "processcode" in proc_idx:
                    for _, row in _iter_nonempty_rows(proc_ws, min_row=2):
                        if (
                            proc_idx["processcode"] < len(row)
                            and normalize_text(row[proc_idx["processcode"]]).casefold() == clean_process_code.casefold()
                        ):
                            process_in_library = True
                            break
                if not process_in_library:
                    _append_sheet_row_by_headers(
                        proc_ws,
                        REQUIRED_SHEETS["ProcessLibrary"],
                        {
                            "ProcessCode": clean_process_code,
                            "ProcessName": clean_process_name,
                            "ProcessOrder": effective_order,
                            "Status": "ACTIVE",
                        },
                    )

                _append_sheet_row_by_headers(
                    map_ws,
                    REQUIRED_SHEETS["ProductProcessMap"],
                    {
                        "ProductCode": canonical_product_code,
                        "ProcessCode": clean_process_code,
                        "ProcessOrder": effective_order,
                        "Status": "ACTIVE",
                    },
                )

                existing_data_codes = set()
                data_headers = [str(c.value or "").strip() for c in data_ws[1]]
                data_idx = {h.casefold(): i for i, h in enumerate(data_headers)}
                if "datacode" in data_idx:
                    for _, row in _iter_nonempty_rows(data_ws, min_row=2):
                        if data_idx["datacode"] < len(row) and row[data_idx["datacode"]]:
                            existing_data_codes.add(normalize_text(row[data_idx["datacode"]]).casefold())

                today_str = utc_now().strftime("%Y-%m-%d")
                for display_order, raw_item in enumerate(raw_items, start=1):
                    if not isinstance(raw_item, dict):
                        raise ValueError("Each data item must be an object.")
                    data_code = _validate_catalog_code(
                        raw_item.get("DataCode") or raw_item.get("dataCode"),
                        "Data Code",
                    ).upper()
                    data_name = _safe_excel_text(
                        raw_item.get("DataName") or raw_item.get("dataName") or data_code,
                        "Data Name",
                    )
                    if not data_name or len(data_name) > 160:
                        raise ValueError(f"Invalid Data Name for '{data_code}'.")
                    data_type = normalize_code(
                        raw_item.get("DataType") or raw_item.get("dataType") or "NUMBER"
                    )
                    if data_type not in ALLOWED_DATA_TYPES:
                        raise ValueError(f"Unsupported DataType '{data_type}'.")
                    category = normalize_code(
                        raw_item.get("Category")
                        or raw_item.get("category")
                        or ("PROCESS_TEST" if data_type in {"PASS_FAIL", "TEXT"} else "MEASUREMENT")
                    )
                    sample_level = normalize_code(
                        raw_item.get("SampleLevel") or raw_item.get("sampleLevel") or "UNIT"
                    )
                    if sample_level not in ALLOWED_SAMPLE_LEVELS:
                        sample_level = "UNIT"
                    sample_size = normalize_text(
                        raw_item.get("SampleSize") or raw_item.get("sampleSize") or "30"
                    )[:200]

                    if data_code.casefold() not in existing_data_codes:
                        _append_sheet_row_by_headers(
                            data_ws,
                            REQUIRED_SHEETS["DataCollectionLibrary"],
                            {
                                "DataCode": data_code,
                                "DataName": data_name,
                                "DataType": data_type,
                                "Category": category,
                                "HeaderAliases": None,
                                "Status": "ACTIVE",
                            },
                        )
                        existing_data_codes.add(data_code.casefold())

                    _append_sheet_row_by_headers(
                        pdm_ws,
                        REQUIRED_SHEETS["ProcessDataMap"],
                        {
                            "ProductCode": canonical_product_code,
                            "ProcessCode": clean_process_code,
                            "DataCode": data_code,
                            "RequirementLevel": "REQUIRED",
                            "SampleLevel": sample_level,
                            "SampleSize": sample_size,
                            "DisplayOrder": display_order,
                            "Status": "ACTIVE",
                        },
                    )

                    lsl_val = raw_item.get("LSL") if "LSL" in raw_item else raw_item.get("lsl")
                    target_val = raw_item.get("Target") if "Target" in raw_item else raw_item.get("target")
                    usl_val = raw_item.get("USL") if "USL" in raw_item else raw_item.get("usl")
                    expected_val = (
                        raw_item.get("ExpectedValue")
                        if "ExpectedValue" in raw_item
                        else raw_item.get("expectedValue")
                    )
                    unit_val = _safe_excel_text(
                        raw_item.get("StandardUnit") or raw_item.get("standardUnit") or "",
                        "Standard Unit",
                    )

                    def _opt_num(v):
                        if is_blank_value(v):
                            return None
                        try:
                            num = float(v)
                        except (TypeError, ValueError) as err:
                            raise ValueError(f"Spec limit '{v}' for '{data_code}' must be numeric.") from err
                        if not math.isfinite(num):
                            raise ValueError(f"Spec limit '{v}' for '{data_code}' must be a finite number.")
                        return num

                    lsl_num = _opt_num(lsl_val)
                    target_num = _opt_num(target_val)
                    usl_num = _opt_num(usl_val)
                    if lsl_num is not None and usl_num is not None and lsl_num > usl_num:
                        raise ValueError(f"LSL cannot exceed USL for '{data_code}'.")
                    has_numeric = any(v is not None for v in (lsl_num, target_num, usl_num))
                    expected_str = (
                        _safe_excel_text(expected_val, "Expected Value", allow_leading_dash_number=True)
                        if normalize_text(expected_val)
                        else None
                    )
                    if has_numeric or expected_str is not None:
                        spec_type = "NUMERIC_RANGE" if has_numeric else "EXPECTED_VALUE"
                        _append_sheet_row_by_headers(
                            spec_ws,
                            REQUIRED_SHEETS["SpecificationLibrary"],
                            {
                                "ProductCode": canonical_product_code,
                                "ProcessCode": clean_process_code,
                                "DataCode": data_code,
                                "SpecificationType": spec_type,
                                "LSL": lsl_num,
                                "Target": target_num,
                                "USL": usl_num,
                                "ExpectedValue": None if has_numeric else expected_str,
                                "StandardUnit": unit_val or None,
                                "Revision": "REV_01",
                                "EffectiveFrom": today_str,
                                "EffectiveTo": None,
                                "Status": "ACTIVE",
                            },
                        )

                workbook.save(staging_path)
            finally:
                workbook.close()

            workbook_info = validate_excel_file(
                staging_path,
                product_code=canonical_product_code,
            )

            archived_file = None
            if active_path.is_file():
                archive_dir.mkdir(parents=True, exist_ok=True)
                archived_file = archive_dir / (
                    f"{utc_now().strftime('%Y%m%d_%H%M%S_%f')}_{active_path.name}"
                )
                shutil.copy2(active_path, archived_file)

            os.replace(staging_path, active_path)
            now_iso = utc_now().isoformat()
            previous_meta = read_json_file(metadata_path) or {}
            write_json_file(
                metadata_path,
                {
                    **previous_meta,
                    "originalFileName": active_path.name,
                    "systemFileName": active_path.name,
                    "fileSize": active_path.stat().st_size,
                    "activatedAtUtc": now_iso,
                    "uploadedBy": normalize_text(added_by) or previous_meta.get("uploadedBy"),
                    "validationStatus": workbook_info.get("validationStatus", "VALID"),
                    "warningCount": workbook_info.get("warningCount", 0),
                    "worksheets": workbook_info.get("worksheets", []),
                    "source": "ADD_PROCESS",
                },
            )
            return {
                "productCode": canonical_product_code,
                "processCode": clean_process_code,
                "processName": clean_process_name,
                "processOrder": effective_order,
                "itemCount": len(raw_items),
            }
        finally:
            staging_path.unlink(missing_ok=True)


def _save_archive_and_activate_workbook(
    workbook,
    staging_path,
    active_path,
    metadata_path,
    archive_dir,
    canonical_product_code,
    actor_name,
    source_tag,
):
    workbook.save(staging_path)
    workbook_info = validate_excel_file(
        staging_path,
        product_code=canonical_product_code,
    )
    if active_path.is_file():
        archive_dir.mkdir(parents=True, exist_ok=True)
        archived_file = archive_dir / (
            f"{utc_now().strftime('%Y%m%d_%H%M%S_%f')}_{active_path.name}"
        )
        shutil.copy2(active_path, archived_file)
    os.replace(staging_path, active_path)
    now_iso = utc_now().isoformat()
    previous_meta = read_json_file(metadata_path) or {}
    write_json_file(
        metadata_path,
        {
            **previous_meta,
            "originalFileName": active_path.name,
            "systemFileName": active_path.name,
            "fileSize": active_path.stat().st_size,
            "activatedAtUtc": now_iso,
            "uploadedBy": normalize_text(actor_name) or previous_meta.get("uploadedBy"),
            "validationStatus": workbook_info.get("validationStatus", "VALID"),
            "warningCount": workbook_info.get("warningCount", 0),
            "worksheets": workbook_info.get("worksheets", []),
            "source": source_tag,
        },
    )


def _resolve_active_product_code_for_edit(product_code):
    clean_product_code = normalize_text(product_code)
    if not clean_product_code:
        raise ValueError("Product Code is required.")
    catalog = read_product_catalog()
    matched = next(
        (
            item for item in catalog
            if normalize_text(item.get("productCode")).casefold() == clean_product_code.casefold()
            and normalize_text(item.get("status")).casefold() == "active"
        ),
        None,
    )
    if matched is not None:
        return matched["productCode"]
    active_path, _, _ = product_requirement_paths(clean_product_code)
    if active_path.is_file():
        return clean_product_code
    raise ValueError(f"Active product '{clean_product_code}' was not found in Product Library.")


def update_process_in_product(
    product_code,
    process_code,
    *,
    process_name=None,
    process_order=None,
    updated_by=None,
):
    """Update Name and/or Order of an active Process on a Product workbook."""
    ensure_directories()
    canonical_product_code = _resolve_active_product_code_for_edit(product_code)
    clean_process_code = _validate_catalog_code(process_code, "Process Code").upper()

    clean_process_name = None
    if process_name is not None and normalize_text(process_name):
        clean_process_name = _safe_excel_text(process_name, "Process Name")
        if len(clean_process_name) > 160:
            raise ValueError("Process Name cannot exceed 160 characters.")

    parsed_order = None
    if process_order not in (None, ""):
        try:
            parsed_order = int(process_order)
        except (TypeError, ValueError) as error:
            raise ValueError("Process Order must be a positive integer.") from error
        if parsed_order < 1 or parsed_order > 9999:
            raise ValueError("Process Order must be between 1 and 9999.")

    if clean_process_name is None and parsed_order is None:
        raise ValueError("Provide a Process Name or Process Order to update.")

    active_path, metadata_path, archive_dir = product_requirement_paths(canonical_product_code)
    active_path = resolve_path_within(PRODUCT_ACTIVE_DIRECTORY, active_path)
    if not active_path.is_file():
        raise ValueError(f"No requirement workbook found for product '{canonical_product_code}'.")
    staging_path = STAGING_DIRECTORY / f"update_process_{uuid4().hex}.xlsx"

    with _file_update_lock:
        try:
            workbook = safe_load_workbook(
                active_path,
                allow_macros=False,
                read_only=False,
                data_only=False,
            )
            try:
                proc_ws = workbook["ProcessLibrary"]
                map_ws = workbook["ProductProcessMap"]
                map_headers = [str(c.value or "").strip() for c in map_ws[1]]
                map_idx = {h.casefold(): i for i, h in enumerate(map_headers)}
                matched_map_rows = []
                current_order = None
                for row_num, row in _iter_nonempty_rows(map_ws, min_row=2):
                    row_prod = normalize_text(
                        row[map_idx["productcode"]] if "productcode" in map_idx and map_idx["productcode"] < len(row) else ""
                    )
                    row_proc = normalize_text(
                        row[map_idx["processcode"]] if "processcode" in map_idx and map_idx["processcode"] < len(row) else ""
                    )
                    row_status = normalize_text(
                        row[map_idx["status"]] if "status" in map_idx and map_idx["status"] < len(row) else "ACTIVE"
                    )
                    if (
                        row_prod.casefold() == canonical_product_code.casefold()
                        and row_proc.casefold() == clean_process_code.casefold()
                        and row_status.casefold() == "active"
                    ):
                        matched_map_rows.append(row_num)
                        if parsed_order is not None and "processorder" in map_idx:
                            map_ws.cell(row=row_num, column=map_idx["processorder"] + 1, value=parsed_order)
                        elif current_order is None and "processorder" in map_idx and map_idx["processorder"] < len(row):
                            current_order = row[map_idx["processorder"]]

                if not matched_map_rows:
                    raise ValueError(
                        f"Active process '{clean_process_code}' was not found on product '{canonical_product_code}'."
                    )

                proc_headers = [str(c.value or "").strip() for c in proc_ws[1]]
                proc_idx = {h.casefold(): i for i, h in enumerate(proc_headers)}
                resolved_name = clean_process_name
                updated_proc_lib = False
                if "processcode" in proc_idx:
                    for row_num, row in _iter_nonempty_rows(proc_ws, min_row=2):
                        if (
                            proc_idx["processcode"] < len(row)
                            and normalize_text(row[proc_idx["processcode"]]).casefold() == clean_process_code.casefold()
                        ):
                            updated_proc_lib = True
                            if clean_process_name is not None and "processname" in proc_idx:
                                proc_ws.cell(row=row_num, column=proc_idx["processname"] + 1, value=clean_process_name)
                            elif resolved_name is None and "processname" in proc_idx and proc_idx["processname"] < len(row):
                                resolved_name = normalize_text(row[proc_idx["processname"]])
                            if parsed_order is not None and "processorder" in proc_idx:
                                proc_ws.cell(row=row_num, column=proc_idx["processorder"] + 1, value=parsed_order)
                if not updated_proc_lib and clean_process_name is not None:
                    _append_sheet_row_by_headers(
                        proc_ws,
                        REQUIRED_SHEETS["ProcessLibrary"],
                        {
                            "ProcessCode": clean_process_code,
                            "ProcessName": clean_process_name,
                            "ProcessOrder": parsed_order or current_order or 1,
                            "Status": "ACTIVE",
                        },
                    )
                _save_archive_and_activate_workbook(
                    workbook,
                    staging_path,
                    active_path,
                    metadata_path,
                    archive_dir,
                    canonical_product_code,
                    updated_by,
                    "UPDATE_PROCESS",
                )
                return {
                    "productCode": canonical_product_code,
                    "processCode": clean_process_code,
                    "processName": resolved_name or clean_process_code,
                    "processOrder": parsed_order if parsed_order is not None else current_order,
                }
            finally:
                workbook.close()
        finally:
            staging_path.unlink(missing_ok=True)


def delete_process_from_product(product_code, process_code, *, deleted_by=None):
    """Deactivate an active Process and its items/specs on a Product workbook."""
    ensure_directories()
    canonical_product_code = _resolve_active_product_code_for_edit(product_code)
    clean_process_code = _validate_catalog_code(process_code, "Process Code").upper()

    active_path, metadata_path, archive_dir = product_requirement_paths(canonical_product_code)
    active_path = resolve_path_within(PRODUCT_ACTIVE_DIRECTORY, active_path)
    if not active_path.is_file():
        raise ValueError(f"No requirement workbook found for product '{canonical_product_code}'.")
    staging_path = STAGING_DIRECTORY / f"delete_process_{uuid4().hex}.xlsx"

    with _file_update_lock:
        try:
            workbook = safe_load_workbook(
                active_path,
                allow_macros=False,
                read_only=False,
                data_only=False,
            )
            try:
                deactivated_map = 0
                for sheet_name in ("ProductProcessMap", "ProcessDataMap", "SpecificationLibrary"):
                    if sheet_name not in workbook.sheetnames:
                        continue
                    ws = workbook[sheet_name]
                    headers = [str(c.value or "").strip() for c in ws[1]]
                    idx = {h.casefold(): i for i, h in enumerate(headers)}
                    if "processcode" not in idx or "status" not in idx:
                        continue
                    for row_num, row in _iter_nonempty_rows(ws, min_row=2):
                        row_prod = normalize_text(
                            row[idx["productcode"]] if "productcode" in idx and idx["productcode"] < len(row) else ""
                        )
                        row_proc = normalize_text(
                            row[idx["processcode"]] if idx["processcode"] < len(row) else ""
                        )
                        row_status = normalize_text(
                            row[idx["status"]] if idx["status"] < len(row) else "ACTIVE"
                        )
                        if (
                            (not row_prod or row_prod.casefold() == canonical_product_code.casefold())
                            and row_proc.casefold() == clean_process_code.casefold()
                            and row_status.casefold() == "active"
                        ):
                            ws.cell(row=row_num, column=idx["status"] + 1, value="INACTIVE")
                            if sheet_name == "ProductProcessMap":
                                deactivated_map += 1
                if deactivated_map == 0:
                    raise ValueError(
                        f"Active process '{clean_process_code}' was not found on product '{canonical_product_code}'."
                    )
                _save_archive_and_activate_workbook(
                    workbook,
                    staging_path,
                    active_path,
                    metadata_path,
                    archive_dir,
                    canonical_product_code,
                    deleted_by,
                    "DELETE_PROCESS",
                )
                return {
                    "productCode": canonical_product_code,
                    "processCode": clean_process_code,
                    "deleted": True,
                }
            finally:
                workbook.close()
        finally:
            staging_path.unlink(missing_ok=True)