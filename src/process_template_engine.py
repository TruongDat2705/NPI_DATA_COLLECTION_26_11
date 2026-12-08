from copy import copy
from datetime import date, datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from src.database import get_application_root
from src.excel_safety import safe_load_workbook, validate_ooxml_archive
from src.requirement_file_manager import (
    ACTIVE_FILE_PATH,
    PRODUCT_ACTIVE_DIRECTORY,
)
from src.template_inspector import (
    inspect_excel_template,
    sanitize_inspection_override,
)

_TEMPLATE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def resolve_path_within(*args, **kwargs):
    from app.security import resolve_path_within as _resolve
    return _resolve(*args, **kwargs)


PROJECT_ROOT = get_application_root()
PROCESS_TEMPLATE_DIRECTORY = PROJECT_ROOT / "storage" / "process_templates"
PROCESS_TEMPLATE_DIRECTORY.mkdir(parents=True, exist_ok=True)
CONFIG_SHEET_NAME = "_AnalysisConfig"
IMAGE_SHEET_NAME = "Images"
CONFIG_HEADERS = (
    "SheetName",
    "ColumnName",
    "Axis",
    "Level",
    "DataCode",
    "DataType",
    "GroupBy",
    "TrendOrder",
)
ACTIVE_REQUIREMENT_PATH = ACTIVE_FILE_PATH
PRODUCT_REQUIREMENT_DIRECTORY = PRODUCT_ACTIVE_DIRECTORY
X_AXIS_HEADERS = frozenset({
    "LOT_ID",
    "RUN_ID",
    "WAFER_ID",
    "STRIP_ID",
    "POSITION_ID",
    "UNIT_ID",
    "DIE_ID",
    "WIRE",
    "POINT_ID",
    "POINT",
    "SAMPLE_NO",
    "CHANNEL",
})
IGNORED_HEADERS = frozenset({"REMARKS", "REMARK", "NOTE", "NOTES"})
DEFAULT_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFFFF")
DEFAULT_HEADER_FILL = PatternFill("solid", fgColor="FF174A70")
DEFAULT_HEADER_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _safe(value):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "").strip()).strip("_")


def _require_safe_segment(value, label):
    safe = _safe(value)
    if not safe:
        raise ValueError(f"Invalid {label}.")
    return safe


def is_image_sheet(sheet_name):
    return str(sheet_name or "").strip().casefold() in {
        IMAGE_SHEET_NAME.casefold(),
        "photo",
        "photos",
    }


def template_paths(product_code, process_code, create_dir=True):
    product_segment = _require_safe_segment(product_code, "product code")
    stem = _require_safe_segment(process_code, "process code")
    product_directory = resolve_path_within(
        PROCESS_TEMPLATE_DIRECTORY,
        PROCESS_TEMPLATE_DIRECTORY / product_segment,
    )
    if create_dir:
        product_directory.mkdir(parents=True, exist_ok=True)
    return (
        resolve_path_within(product_directory, product_directory / f"{stem}.xlsx"),
        resolve_path_within(product_directory, product_directory / f"{stem}.json"),
    )


def _validate_template_id(template_id):
    cleaned = str(template_id or "").strip()
    if not _TEMPLATE_ID_RE.fullmatch(cleaned):
        raise ValueError("Invalid template identifier.")
    return cleaned


def template_collection_dir(product_code, process_code, create_dir=True):
    product_segment = _require_safe_segment(product_code, "product code")
    stem = _require_safe_segment(process_code, "process code")
    product_directory = resolve_path_within(
        PROCESS_TEMPLATE_DIRECTORY,
        PROCESS_TEMPLATE_DIRECTORY / product_segment,
    )
    collection_dir = resolve_path_within(
        product_directory,
        product_directory / f"{stem}_templates",
    )
    if create_dir:
        collection_dir.mkdir(parents=True, exist_ok=True)
    return collection_dir


def template_entry_paths(product_code, process_code, template_id, create_dir=True):
    safe_id = _validate_template_id(template_id)
    if safe_id == "LEGACY":
        return template_paths(product_code, process_code, create_dir=create_dir)
    collection_dir = template_collection_dir(
        product_code,
        process_code,
        create_dir=create_dir,
    )
    return (
        resolve_path_within(collection_dir, collection_dir / f"{safe_id}.xlsx"),
        resolve_path_within(collection_dir, collection_dir / f"{safe_id}.json"),
    )


def template_download_path(product_code, process_code, template_id=None):
    safe_id = _validate_template_id(template_id) if template_id else "LEGACY"
    xlsx_path, metadata_path = (
        template_paths(product_code, process_code, create_dir=False)
        if safe_id == "LEGACY"
        else template_entry_paths(product_code, process_code, safe_id, create_dir=False)
    )
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        original_name = metadata.get("originalFileName")
        extension = Path(original_name or "").suffix.lower()
        if extension in {".xlsx", ".xlsm"}:
            original_path = resolve_path_within(
                xlsx_path.parent,
                xlsx_path.with_name(f"{xlsx_path.stem}.original{extension}"),
            )
            if original_path.is_file():
                return original_path, original_name
    if safe_id == "LEGACY" and not xlsx_path.is_file():
        entries = list_process_templates_for(product_code, process_code)
        if entries:
            return template_download_path(
                product_code,
                process_code,
                template_id=entries[0].get("templateId"),
            )
    return xlsx_path, xlsx_path.name


def existing_template_path(product_code, process_code, template_id=None):
    safe_id = _validate_template_id(template_id) if template_id else "LEGACY"
    xlsx_path, _ = (
        template_paths(product_code, process_code, create_dir=False)
        if safe_id == "LEGACY"
        else template_entry_paths(product_code, process_code, safe_id, create_dir=False)
    )
    if xlsx_path.is_file():
        return xlsx_path
    download_path, _ = template_download_path(
        product_code,
        process_code,
        template_id=safe_id,
    )
    if download_path.is_file():
        return download_path
    return None


def delete_template(product_code, process_code):
    product_segment = _require_safe_segment(product_code, "product code")
    stem = _require_safe_segment(process_code, "process code")
    product_directory = resolve_path_within(
        PROCESS_TEMPLATE_DIRECTORY,
        PROCESS_TEMPLATE_DIRECTORY / product_segment,
    )
    if not product_directory.is_dir():
        return False
    deleted = False
    for filename in (
        f"{stem}.xlsx",
        f"{stem}.json",
        f"{stem}.original.xlsx",
        f"{stem}.original.xlsm",
    ):
        candidate = resolve_path_within(
            product_directory,
            product_directory / filename,
        )
        if candidate.is_file():
            candidate.unlink()
            deleted = True
    if (
        product_directory.is_dir()
        and product_directory != PROCESS_TEMPLATE_DIRECTORY.resolve()
        and not any(product_directory.iterdir())
    ):
        product_directory.rmdir()
    return deleted


def _normalize_request_item(raw, catalog=None):
    data_code = str(raw.get("data_code") or raw.get("DataCode") or "").strip()
    catalog_meta = (catalog or {}).get(data_code.upper(), {})
    data_type = str(
        raw.get("data_type")
        or raw.get("DataType")
        or catalog_meta.get("dataType")
        or ""
    ).strip()
    category = str(
        raw.get("category")
        or raw.get("Category")
        or catalog_meta.get("category")
        or ""
    ).strip()
    return {
        "data_code": data_code,
        "data_name": str(raw.get("data_name") or raw.get("DataName") or "").strip(),
        "data_type": data_type,
        "category": category,
        "sample_level": raw.get("sample_level") if "sample_level" in raw else raw.get("SampleLevel"),
        "sample_size": raw.get("sample_size") if "sample_size" in raw else raw.get("SampleSize"),
        "lsl": raw.get("lsl") if "lsl" in raw else raw.get("LSL"),
        "target": raw.get("target") if "target" in raw else raw.get("Target"),
        "usl": raw.get("usl") if "usl" in raw else raw.get("USL"),
        "expected_value": (
            raw.get("expected_value")
            if "expected_value" in raw
            else raw.get("ExpectedValue")
        ),
        "standard_unit": (
            raw.get("standard_unit")
            if "standard_unit" in raw
            else raw.get("StandardUnit")
        ),
    }


def _has_value(value):
    return value not in (None, "")


def _build_item_comment(item):
    lines = [
        f"DataName: {item['data_name'] or item['data_code']}",
        f"DataType: {item['data_type'] or 'NUMBER'}",
    ]
    if _has_value(item.get("category")):
        lines.append(f"Category: {item['category']}")
    if _has_value(item.get("sample_level")):
        lines.append(f"SampleLevel: {item['sample_level']}")
    if _has_value(item.get("sample_size")):
        lines.append(f"SampleSize: {item['sample_size']}")
    spec_parts = []
    for label, key in (("LSL", "lsl"), ("Target", "target"), ("USL", "usl")):
        if _has_value(item.get(key)):
            spec_parts.append(f"{label}: {item[key]}")
    if _has_value(item.get("expected_value")):
        spec_parts.append(f"Expected: {item['expected_value']}")
    if _has_value(item.get("standard_unit")):
        spec_parts.append(f"Unit: {item['standard_unit']}")
    if spec_parts:
        lines.append(" | ".join(spec_parts))
    return Comment("\n".join(lines), "NPI Data Collection")


def _pick_target_worksheet(workbook, item):
    data_sheets = [
        sheet
        for sheet in workbook.worksheets
        if sheet.title != CONFIG_SHEET_NAME
        and not is_image_sheet(sheet.title)
        and not sheet.title.startswith("_")
    ]
    if not data_sheets:
        return None
    is_process_test = (
        str(item.get("category") or "").strip().upper() == "PROCESS_TEST"
        or str(item.get("data_type") or "").strip().upper() in {"PASS_FAIL", "TEXT"}
    )
    preferred = "process_test" if is_process_test else "measurement"
    for sheet in data_sheets:
        if sheet.title.strip().casefold() == preferred:
            return sheet
    return data_sheets[0]


def _style_added_header(worksheet, target_cell, source_max_col):
    source_cell = None
    for col_idx in range(source_max_col, 0, -1):
        candidate = worksheet.cell(row=1, column=col_idx)
        if (
            candidate.value not in (None, "")
            and getattr(candidate.fill, "fill_type", None) == "solid"
        ):
            source_cell = candidate
            break
    if source_cell is not None:
        target_cell.font = copy(source_cell.font)
        target_cell.fill = copy(source_cell.fill)
        target_cell.alignment = copy(source_cell.alignment)
        if source_cell.border:
            target_cell.border = copy(source_cell.border)
    else:
        target_cell.font = copy(DEFAULT_HEADER_FONT)
        target_cell.fill = copy(DEFAULT_HEADER_FILL)
        target_cell.alignment = copy(DEFAULT_HEADER_ALIGNMENT)


def _add_pass_fail_validation(worksheet, column_letter):
    target_range = f"{column_letter}2:{column_letter}5000"
    if any(
        validation.type == "list" and str(validation.sqref) == target_range
        for validation in worksheet.data_validations.dataValidation
    ):
        return
    validation = DataValidation(
        type="list",
        formula1='"PASS,FAIL,OK,NG"',
        allow_blank=True,
    )
    validation.promptTitle = "Select result"
    validation.prompt = "Choose PASS, FAIL, OK, or NG."
    validation.errorTitle = "Invalid value"
    validation.error = "Select PASS, FAIL, OK, or NG."
    validation.showErrorMessage = True
    worksheet.add_data_validation(validation)
    validation.add(target_range)


def _cell_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return ""
    return value


def _open_workbook(source):
    is_path = isinstance(source, (str, Path))
    if isinstance(source, BytesIO):
        source.seek(0)
    return safe_load_workbook(
        source,
        data_only=False,
        read_only=False,
        keep_vba=bool(is_path and Path(source).suffix.lower() == ".xlsm"),
    )


def add_request_items_to_template(file_path, items, product_code=None):
    catalog = _product_data_catalog(product_code)
    normalized_items = []
    selected_by_code = {}
    for raw_item in items or []:
        if not isinstance(raw_item, dict):
            continue
        item = _normalize_request_item(raw_item, catalog)
        if not item["data_code"]:
            continue
        normalized_items.append(item)
        selected_by_code.setdefault(item["data_code"].casefold(), item)

    workbook = safe_load_workbook(file_path)
    try:
        config_sheet = (
            workbook[CONFIG_SHEET_NAME]
            if CONFIG_SHEET_NAME in workbook.sheetnames
            else None
        )
        config_by_sheet_col = {}
        configured_y_codes = set()
        if config_sheet is not None:
            for row_idx, row in enumerate(
                config_sheet.iter_rows(min_row=2, values_only=True),
                start=2,
            ):
                sheet_name = str(row[0] or "").strip() if len(row) > 0 else ""
                col_name = str(row[1] or "").strip() if len(row) > 1 else ""
                axis = str(row[2] or "").strip().upper() if len(row) > 2 else ""
                data_code = str(row[4] or "").strip() if len(row) > 4 else ""
                if sheet_name and col_name:
                    config_by_sheet_col[(sheet_name, col_name.casefold())] = (
                        row_idx,
                        row,
                    )
                if axis == "Y" and data_code:
                    configured_y_codes.add(data_code.casefold())

        changed = False
        existing_headers = set()
        data_sheets = [
            sheet
            for sheet in workbook.worksheets
            if sheet.title != CONFIG_SHEET_NAME
            and not is_image_sheet(sheet.title)
            and not sheet.title.startswith("_")
        ]
        if not data_sheets:
            return None, False

        for worksheet in data_sheets:
            for col_idx, cell in enumerate(worksheet[1], start=1):
                header_text = str(cell.value or "").strip()
                if not header_text:
                    continue
                header_key = header_text.casefold()
                existing_headers.add(header_key)
                inferred_role, _ = _header_role(header_text)
                cfg_entry = config_by_sheet_col.get((worksheet.title, header_key))
                if cfg_entry is not None:
                    cfg_row_idx, cfg_row = cfg_entry
                    axis = str(cfg_row[2] or "").strip().upper() or (
                        "X"
                        if inferred_role == "X_AXIS"
                        else ("IGNORE" if inferred_role == "IGNORE" else "Y")
                    )
                    cfg_data_code = str(cfg_row[4] or "").strip() if len(cfg_row) > 4 else ""
                else:
                    cfg_row_idx = None
                    axis = {"X_AXIS": "X", "IGNORE": "IGNORE"}.get(inferred_role, "Y")
                    cfg_data_code = header_text if axis == "Y" else ""

                if cfg_data_code:
                    existing_headers.add(cfg_data_code.casefold())

                if inferred_role == "IGNORE":
                    if (
                        config_sheet is not None
                        and cfg_row_idx is not None
                        and axis != "IGNORE"
                    ):
                        config_sheet.cell(row=cfg_row_idx, column=3, value="IGNORE")
                        config_sheet.cell(row=cfg_row_idx, column=5, value="")
                        changed = True
                    continue

                if axis == "Y" and selected_by_code:
                    matched_item = (
                        selected_by_code.get(header_key)
                        or (selected_by_code.get(cfg_data_code.casefold()) if cfg_data_code else None)
                    )
                    col_letter = get_column_letter(col_idx)
                    if matched_item is None:
                        worksheet.column_dimensions[col_letter].hidden = True
                        if config_sheet is not None and cfg_row_idx is not None:
                            config_sheet.cell(row=cfg_row_idx, column=3, value="IGNORE")
                        changed = True
                    else:
                        if col_letter in worksheet.column_dimensions:
                            worksheet.column_dimensions[col_letter].hidden = False
                        if matched_item.get("data_name") or any(
                            _has_value(matched_item.get(field))
                            for field in ("lsl", "target", "usl", "expected_value", "standard_unit", "sample_size")
                        ):
                            cell.comment = _build_item_comment(matched_item)

        present_codes = existing_headers | configured_y_codes
        missing_items = []
        seen_codes = set()
        for item in normalized_items:
            key = item["data_code"].casefold()
            if key in seen_codes or key in present_codes:
                continue
            seen_codes.add(key)
            missing_items.append(item)

        if missing_items and config_sheet is not None:
            next_trend_order = max(
                (
                    int(row[7])
                    for row in config_sheet.iter_rows(min_row=2, values_only=True)
                    if len(row) > 7 and str(row[7] or "").isdigit()
                ),
                default=0,
            ) + 1
            for item in missing_items:
                worksheet = _pick_target_worksheet(workbook, item)
                if worksheet is None:
                    return None, False
                data_code = item["data_code"]
                source_max_col = worksheet.max_column
                column_index = source_max_col + 1
                col_letter = get_column_letter(column_index)
                header_cell = worksheet.cell(row=1, column=column_index, value=data_code)
                _style_added_header(worksheet, header_cell, source_max_col)
                worksheet.column_dimensions[col_letter].width = max(
                    16, min(32, len(data_code) + 4)
                )
                header_cell.comment = _build_item_comment(item)
                if item["data_type"].upper() == "PASS_FAIL":
                    _add_pass_fail_validation(worksheet, col_letter)
                if worksheet.auto_filter.ref:
                    worksheet.auto_filter.ref = f"A1:{col_letter}1"
                config_sheet.append([
                    worksheet.title,
                    data_code,
                    "Y",
                    None,
                    data_code,
                    item["data_type"] or "NUMBER",
                    None,
                    next_trend_order,
                ])
                next_trend_order += 1
                changed = True

        output = BytesIO()
        workbook.save(output)
        output.seek(0)
        return output, changed
    finally:
        workbook.close()


def preview_workbook(
    source,
    file_name,
    sheet=None,
    start=1,
    end=200,
    skip_hidden_columns=True,
):
    workbook = _open_workbook(source)
    try:
        names = [name for name in workbook.sheetnames if not name.startswith("_")]
        if not names:
            names = list(workbook.sheetnames)
        worksheet = workbook[sheet] if sheet in names else workbook[names[0]]

        raw_images = []
        for index, image in enumerate(worksheet._images):
            position = getattr(image.anchor, "_from", None)
            raw_images.append({
                "index": index,
                "row": position.row + 1 if position else None,
                "column": position.col + 1 if position else None,
                "width": image.width,
                "height": image.height,
            })
        image_rows = [img["row"] for img in raw_images if img["row"] is not None]
        image_cols = [
            img["column"]
            for img in raw_images
            if img["column"] is not None and img["column"] <= 100
        ]
        raw_max_col = min(max(worksheet.max_column, max(image_cols, default=1)), 100)
        raw_max_row = max(worksheet.max_row, max(image_rows, default=1))
        end = min(
            max(end, max(image_rows, default=start)),
            start + 499,
            raw_max_row,
        )

        visible_cols = []
        hidden_columns = []
        for col_idx in range(1, raw_max_col + 1):
            col_letter = get_column_letter(col_idx)
            dimension = worksheet.column_dimensions.get(col_letter)
            is_hidden = bool(dimension is not None and dimension.hidden)
            if skip_hidden_columns and is_hidden:
                header_val = worksheet.cell(row=1, column=col_idx).value
                if header_val not in (None, ""):
                    hidden_columns.append(str(header_val).strip())
                continue
            visible_cols.append((col_idx, col_letter))

        if not visible_cols:
            visible_cols = [(1, "A")]

        visible_col_map = {
            orig_col: visible_idx + 1
            for visible_idx, (orig_col, _) in enumerate(visible_cols)
        }
        images = []
        for img in raw_images:
            orig_col = img["column"]
            if orig_col is not None and orig_col not in visible_col_map:
                continue
            images.append({
                **img,
                "column": visible_col_map[orig_col] if orig_col is not None else None,
            })

        header_comments = {}
        for visible_idx, (orig_col, _) in enumerate(visible_cols):
            header_cell = worksheet.cell(row=1, column=orig_col)
            if header_cell.comment and header_cell.comment.text:
                header_comments[visible_idx] = str(header_cell.comment.text)

        rows = [
            [
                _cell_value(worksheet.cell(row=row_idx, column=orig_col).value)
                for orig_col, _ in visible_cols
            ]
            for row_idx in range(start, end + 1)
        ]

        return {
            "fileName": file_name,
            "sheets": names,
            "sheetName": worksheet.title,
            "startRow": start,
            "endRow": end,
            "maxRow": raw_max_row,
            "maxColumn": len(visible_cols),
            "columnLabels": [label for _, label in visible_cols],
            "rows": rows,
            "mergedRanges": (
                []
                if hidden_columns
                else [str(merged) for merged in worksheet.merged_cells.ranges]
            ),
            "images": images,
            "hiddenColumns": hidden_columns,
            "headerComments": header_comments,
        }
    finally:
        workbook.close()


def preview_workbook_image(source, sheet, image_index):
    workbook = _open_workbook(source)
    try:
        if sheet not in workbook.sheetnames or str(sheet).startswith("_"):
            raise KeyError("Worksheet was not found.")
        images = workbook[sheet]._images
        if image_index < 0 or image_index >= len(images):
            raise IndexError("Image was not found.")
        image = images[image_index]
        image_type = {
            "png": "image/png",
            "jpeg": "image/jpeg",
            "jpg": "image/jpeg",
            "gif": "image/gif",
            "bmp": "image/bmp",
        }.get(str(image.format).lower())
        if not image_type:
            raise ValueError(
                "This embedded image format is not supported for preview."
            )
        return {"data": image._data(), "mimetype": image_type}
    finally:
        workbook.close()


def migrate_flat_templates():
    for metadata_path in PROCESS_TEMPLATE_DIRECTORY.glob("*.json"):
        match = re.match(
            r"^(?P<product>.+)__(?P<process>.+)\.json$",
            metadata_path.name,
        )
        if not match:
            continue
        product = match.group("product")
        process = match.group("process")
        destination_xlsx, destination_json = template_paths(
            product,
            process,
        )
        source_xlsx = metadata_path.with_suffix(".xlsx")
        if not destination_json.exists():
            shutil.move(str(metadata_path), str(destination_json))
        if source_xlsx.exists() and not destination_xlsx.exists():
            shutil.move(str(source_xlsx), str(destination_xlsx))


migrate_flat_templates()


def inspect_workbook(file_path):
    workbook = safe_load_workbook(file_path, read_only=True, data_only=True)
    try:
        sheets = []
        for worksheet in workbook.worksheets:
            if worksheet.title.startswith("_") or is_image_sheet(worksheet.title):
                continue
            headers = []
            non_empty_columns = set()
            rows = worksheet.iter_rows(values_only=True)
            for row_index, row in enumerate(rows):
                values = list(row)
                if row_index == 0:
                    headers = [str(value).strip() if value is not None else "" for value in values]
                for column_index, value in enumerate(values):
                    if value not in (None, ""):
                        non_empty_columns.add(column_index)
            sheets.append({
                "name": worksheet.title,
                "headers": headers,
                "nonEmptyColumns": sorted(non_empty_columns),
            })
        return sheets
    finally:
        workbook.close()


def _header_role(header):
    normalized = str(header or "").strip().upper()
    if normalized in X_AXIS_HEADERS:
        return "X_AXIS", normalized
    if normalized in IGNORED_HEADERS:
        return "IGNORE", ""
    return "Y_AXIS", ""


def _resolve_requirement_workbook(product_code=None):
    if product_code:
        raw_code = str(product_code).strip()
        candidate_names = []
        safe_code = _safe(raw_code)
        if safe_code:
            candidate_names.append(f"{safe_code}.xlsx")
        if (
            raw_code
            and Path(raw_code).name == raw_code
            and "/" not in raw_code
            and "\\" not in raw_code
            and ".." not in raw_code
        ):
            name = f"{raw_code}.xlsx"
            if name not in candidate_names:
                candidate_names.append(name)
        for filename in candidate_names:
            try:
                path = resolve_path_within(
                    PRODUCT_REQUIREMENT_DIRECTORY,
                    PRODUCT_REQUIREMENT_DIRECTORY / filename,
                )
            except ValueError:
                continue
            if path.is_file():
                return path
    if ACTIVE_REQUIREMENT_PATH.is_file() and not ACTIVE_REQUIREMENT_PATH.is_symlink():
        return ACTIVE_REQUIREMENT_PATH
    return None


def _product_data_catalog(product_code=None):
    workbook_path = _resolve_requirement_workbook(product_code)
    if workbook_path is None:
        return {}
    source = safe_load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        if "DataCollectionLibrary" not in source.sheetnames:
            return {}
        rows = source["DataCollectionLibrary"].iter_rows(values_only=True)
        headers = [str(h or "").strip() for h in next(rows, ())]
        header_lookup = {name.casefold(): idx for idx, name in enumerate(headers)}
        code_idx = header_lookup.get("datacode", 0)
        type_idx = header_lookup.get("datatype", 2)
        cat_idx = header_lookup.get("category", 3)
        catalog = {}
        for row in rows:
            if len(row) <= code_idx or row[code_idx] in (None, ""):
                continue
            code = str(row[code_idx]).strip().upper()
            data_type = (
                str(row[type_idx]).strip()
                if len(row) > type_idx and row[type_idx] not in (None, "")
                else ""
            )
            category = (
                str(row[cat_idx]).strip()
                if len(row) > cat_idx and row[cat_idx] not in (None, "")
                else ""
            )
            catalog[code] = {"dataType": data_type, "category": category}
        return catalog
    finally:
        source.close()


def _data_types(product_code=None):
    return {
        code: meta["dataType"]
        for code, meta in _product_data_catalog(product_code).items()
        if meta.get("dataType")
    }


def write_template_config(file_path, product_code=None):
    workbook = safe_load_workbook(file_path)
    try:
        data_types = _data_types(product_code)
        for sheet_name in ("_Instructions", "_TemplateConfig"):
            if sheet_name in workbook.sheetnames:
                del workbook[sheet_name]
        if CONFIG_SHEET_NAME in workbook.sheetnames:
            del workbook[CONFIG_SHEET_NAME]
        config = workbook.create_sheet(CONFIG_SHEET_NAME, 0)
        config.append(CONFIG_HEADERS)
        trend_order = 1
        for worksheet in workbook.worksheets:
            if worksheet.title == CONFIG_SHEET_NAME or is_image_sheet(worksheet.title):
                continue
            x_level = 1
            headers = [
                str(cell.value).strip() if cell.value is not None else ""
                for cell in worksheet[1]
            ]
            for header in headers:
                if not header:
                    continue
                role, group_by = _header_role(header)
                axis = {"X_AXIS": "X", "IGNORE": "IGNORE"}.get(role, "Y")
                level = x_level if axis == "X" else ""
                data_code = header if axis == "Y" else ""
                data_type = (
                    data_types.get(header.upper(), "NUMBER")
                    if axis == "Y"
                    else "TEXT"
                )
                config.append([
                    worksheet.title,
                    header,
                    axis,
                    level,
                    data_code,
                    data_type,
                    group_by,
                    trend_order,
                ])
                if axis == "X":
                    x_level += 1
                trend_order += 1
            channel_column = next(
                (
                    index
                    for index, header in enumerate(headers, start=1)
                    if header.upper() == "CHANNEL"
                ),
                None,
            )
            if channel_column is not None:
                column_letter = get_column_letter(channel_column)
                target_range = f"{column_letter}2:{column_letter}1048576"
                worksheet.cell(
                    row=1,
                    column=channel_column,
                ).comment = Comment(
                    "Channel 1 = horizontal cut direction; "
                    "Channel 2 = vertical cut direction. "
                    "Enter a separate row for each channel.",
                    "NPI Data Collection",
                )
                if not any(
                    validation.type == "list"
                    and str(validation.sqref) == target_range
                    for validation in worksheet.data_validations.dataValidation
                ):
                    channel_validation = DataValidation(
                        type="list",
                        formula1='"1,2"',
                        allow_blank=True,
                    )
                    channel_validation.promptTitle = "Select cut channel"
                    channel_validation.prompt = (
                        "1 = horizontal cut; 2 = vertical cut."
                    )
                    channel_validation.errorTitle = "Invalid channel"
                    channel_validation.error = "Select channel 1 or 2."
                    channel_validation.showErrorMessage = True
                    channel_validation.showInputMessage = True
                    worksheet.add_data_validation(channel_validation)
                    channel_validation.add(target_range)
        for cell in config[1]:
            header_font = copy(cell.font)
            header_font.bold = True
            cell.font = header_font
        config.freeze_panes = "A2"
        config.auto_filter.ref = config.dimensions
        config.column_dimensions["A"].width = 18
        config.column_dimensions["B"].width = 24
        config.column_dimensions["C"].width = 12
        config.column_dimensions["D"].width = 10
        config.column_dimensions["E"].width = 18
        config.column_dimensions["F"].width = 14
        config.column_dimensions["G"].width = 18
        config.column_dimensions["H"].width = 12
        config["C1"].comment = Comment(
            "Choose X for hierarchy/index columns, Y for measured data, "
            "or IGNORE to exclude a column from analysis.",
            "NPI Data Collection",
        )
        config["D1"].comment = Comment(
            "For X columns, use 1 for the highest level and increase "
            "the number for each lower JMP-style hierarchy level.",
            "NPI Data Collection",
        )
        axis_validation = DataValidation(
            type="list",
            formula1='"X,Y,IGNORE"',
            allow_blank=False,
        )
        level_validation = DataValidation(
            type="whole",
            operator="between",
            formula1="1",
            formula2="99",
            allow_blank=True,
        )
        config.add_data_validation(axis_validation)
        config.add_data_validation(level_validation)
        axis_validation.add("C2:C1048576")
        level_validation.add("D2:D1048576")
        workbook.save(file_path)
    finally:
        workbook.close()


def read_template_config(file_path):
    workbook = safe_load_workbook(file_path, read_only=True, data_only=True)
    try:
        sheet_name = CONFIG_SHEET_NAME
        if sheet_name not in workbook.sheetnames:
            sheet_name = "_TemplateConfig"
        if sheet_name not in workbook.sheetnames:
            return []
        rows = workbook[sheet_name].iter_rows(
            values_only=True
        )
        headers = list(next(rows, ()))
        return [
            dict(zip(headers, row))
            for row in rows
            if any(value not in (None, "") for value in row)
        ]
    finally:
        workbook.close()


def _write_validated_template(
    uploaded_file,
    xlsx_path,
    metadata_path,
    product_code,
    process_code,
    uploaded_by,
    template_id,
    template_name="",
):
    original_name = Path(
        uploaded_file.filename or "template.xlsx"
    ).name
    extension = Path(original_name).suffix.lower()
    if extension not in {".xlsx", ".xlsm"}:
        raise ValueError("Only .xlsx and .xlsm files are supported.")
    uploaded_bytes = uploaded_file.read()
    if not uploaded_bytes:
        raise ValueError("The uploaded template file is empty.")
    if len(uploaded_bytes) > 50 * 1024 * 1024:
        raise ValueError("The uploaded template file exceeds the 50 MB limit.")
    validate_ooxml_archive(
        uploaded_bytes,
        allow_macros=(extension == ".xlsm"),
    )
    original_path = resolve_path_within(
        xlsx_path.parent,
        xlsx_path.with_name(f"{xlsx_path.stem}.original{extension}"),
    )
    nonce = uuid4().hex
    temp_original = xlsx_path.parent / f".{xlsx_path.stem}.{nonce}.orig{extension}"
    temp_xlsx = xlsx_path.parent / f".{xlsx_path.stem}.{nonce}.xlsx"
    temp_meta = xlsx_path.parent / f".{xlsx_path.stem}.{nonce}.json"
    clean_name = str(template_name or "").strip()[:120] or Path(original_name).stem
    try:
        temp_original.write_bytes(uploaded_bytes)
        temp_xlsx.write_bytes(uploaded_bytes)
        write_template_config(temp_xlsx, product_code=product_code)
        inspection = inspect_excel_template(temp_original)
        metadata = {
            "templateId": template_id,
            "templateName": clean_name,
            "productCode": product_code,
            "processCode": process_code,
            "uploadedBy": uploaded_by,
            "uploadedAtUtc": datetime.now(timezone.utc).isoformat(),
            "fileName": original_name,
            "originalFileName": original_name,
            "storedFileName": xlsx_path.name,
            "configSheet": CONFIG_SHEET_NAME,
            "configuration": read_template_config(temp_xlsx),
            "sheets": inspect_workbook(temp_xlsx),
            "inspection": inspection,
        }
        temp_meta.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        os.replace(temp_original, original_path)
        os.replace(temp_xlsx, xlsx_path)
        os.replace(temp_meta, metadata_path)
        return metadata
    finally:
        for temp_path in (temp_original, temp_xlsx, temp_meta):
            temp_path.unlink(missing_ok=True)


def save_template(uploaded_file, product_code, process_code, uploaded_by):
    xlsx_path, metadata_path = template_paths(product_code, process_code)
    return _write_validated_template(
        uploaded_file,
        xlsx_path,
        metadata_path,
        product_code,
        process_code,
        uploaded_by,
        template_id="LEGACY",
    )


def save_process_template_entry(
    uploaded_file,
    product_code,
    process_code,
    uploaded_by,
    template_name="",
):
    template_id = f"TPL-{uuid4().hex[:8].upper()}"
    xlsx_path, metadata_path = template_entry_paths(
        product_code,
        process_code,
        template_id,
        create_dir=True,
    )
    return _write_validated_template(
        uploaded_file,
        xlsx_path,
        metadata_path,
        product_code,
        process_code,
        uploaded_by,
        template_id=template_id,
        template_name=template_name,
    )


def _normalize_loaded_metadata(metadata, fallback_id="LEGACY", product_code=""):
    item = dict(metadata or {})
    item.setdefault("templateId", fallback_id)
    if not item.get("templateName"):
        item["templateName"] = Path(str(item.get("fileName") or "Template")).stem
    if product_code:
        item.setdefault("productCode", product_code)
    return item


def load_template_metadata(product_code, process_code, template_id=None):
    safe_id = _validate_template_id(template_id) if template_id else "LEGACY"
    _, metadata_path = (
        template_paths(product_code, process_code, create_dir=False)
        if safe_id == "LEGACY"
        else template_entry_paths(product_code, process_code, safe_id, create_dir=False)
    )
    if not metadata_path.is_file():
        return None
    return _normalize_loaded_metadata(
        json.loads(metadata_path.read_text(encoding="utf-8")),
        fallback_id=safe_id,
        product_code=product_code,
    )


def list_process_templates_for(product_code, process_code):
    templates = []
    legacy = load_template_metadata(product_code, process_code, template_id="LEGACY")
    if legacy is not None:
        templates.append(legacy)
    collection_dir = template_collection_dir(
        product_code,
        process_code,
        create_dir=False,
    )
    if collection_dir.is_dir():
        for metadata_path in sorted(collection_dir.glob("*.json")):
            try:
                raw = json.loads(metadata_path.read_text(encoding="utf-8"))
                templates.append(
                    _normalize_loaded_metadata(
                        raw,
                        fallback_id=metadata_path.stem,
                        product_code=product_code,
                    )
                )
            except (OSError, ValueError):
                continue
    templates.sort(key=lambda item: str(item.get("uploadedAtUtc") or ""), reverse=True)
    return templates


def get_template_by_id(product_code, process_code, template_id="LEGACY"):
    safe_id = _validate_template_id(template_id or "LEGACY")
    xlsx_path, _ = template_entry_paths(
        product_code,
        process_code,
        safe_id,
        create_dir=False,
    )
    download_path, download_name = template_download_path(
        product_code,
        process_code,
        template_id=safe_id,
    )
    metadata = load_template_metadata(
        product_code,
        process_code,
        template_id=safe_id,
    )
    return xlsx_path, download_path, download_name, metadata


def get_or_compute_template_inspection(product_code, process_code, template_id="LEGACY"):
    safe_id = _validate_template_id(template_id or "LEGACY")
    metadata = load_template_metadata(product_code, process_code, template_id=safe_id)
    if metadata is None:
        return None
    if isinstance(metadata.get("inspection"), dict) and metadata["inspection"].get("sheets") is not None:
        return metadata
    _, download_path, _, _ = get_template_by_id(product_code, process_code, safe_id)
    if not download_path.is_file():
        return metadata
    inspection = inspect_excel_template(download_path)
    metadata["inspection"] = inspection
    _, metadata_path = template_entry_paths(product_code, process_code, safe_id, create_dir=False)
    nonce = uuid4().hex
    temp_meta = metadata_path.parent / f".{metadata_path.stem}.{nonce}.json"
    try:
        temp_meta.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        os.replace(temp_meta, metadata_path)
    finally:
        temp_meta.unlink(missing_ok=True)
    return metadata


def update_template_inspection(
    product_code,
    process_code,
    template_id,
    inspection_payload,
    template_name=None,
):
    safe_id = _validate_template_id(template_id or "LEGACY")
    metadata = load_template_metadata(product_code, process_code, template_id=safe_id)
    if metadata is None:
        return None
    if inspection_payload is not None:
        metadata["inspection"] = sanitize_inspection_override(inspection_payload)
    if template_name is not None:
        clean_name = str(template_name).strip()[:120]
        if clean_name:
            metadata["templateName"] = clean_name
    _, metadata_path = template_entry_paths(product_code, process_code, safe_id, create_dir=False)
    nonce = uuid4().hex
    temp_meta = metadata_path.parent / f".{metadata_path.stem}.{nonce}.json"
    try:
        temp_meta.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        os.replace(temp_meta, metadata_path)
    finally:
        temp_meta.unlink(missing_ok=True)
    return metadata


def delete_template_by_id(product_code, process_code, template_id="LEGACY"):
    safe_id = _validate_template_id(template_id or "LEGACY")
    if safe_id == "LEGACY":
        return delete_template(product_code, process_code)
    collection_dir = template_collection_dir(
        product_code,
        process_code,
        create_dir=False,
    )
    if not collection_dir.is_dir():
        return False
    deleted = False
    for filename in (
        f"{safe_id}.xlsx",
        f"{safe_id}.json",
        f"{safe_id}.original.xlsx",
        f"{safe_id}.original.xlsm",
    ):
        candidate = resolve_path_within(collection_dir, collection_dir / filename)
        if candidate.is_file():
            candidate.unlink()
            deleted = True
    if collection_dir.is_dir() and not any(collection_dir.iterdir()):
        collection_dir.rmdir()
    return deleted


def list_templates():
    templates = []
    for metadata_path in sorted(
        list(PROCESS_TEMPLATE_DIRECTORY.glob("*/*.json"))
        + list(PROCESS_TEMPLATE_DIRECTORY.glob("*/*_templates/*.json"))
    ):
        try:
            metadata = json.loads(
                metadata_path.read_text(encoding="utf-8")
            )
            parent = metadata_path.parent
            product_code = (
                parent.parent.name
                if parent.name.endswith("_templates")
                else parent.name
            )
            fallback_id = (
                metadata_path.stem
                if parent.name.endswith("_templates")
                else "LEGACY"
            )
            templates.append(
                _normalize_loaded_metadata(
                    metadata,
                    fallback_id=fallback_id,
                    product_code=product_code,
                )
            )
        except (OSError, ValueError):
            continue
    templates.sort(key=lambda item: str(item.get("uploadedAtUtc") or ""), reverse=True)
    return templates
