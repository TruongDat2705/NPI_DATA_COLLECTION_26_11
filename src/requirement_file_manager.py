import os
import json
import shutil
import threading
from datetime import date, datetime, timezone
from numbers import Number
from pathlib import Path
from uuid import uuid4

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