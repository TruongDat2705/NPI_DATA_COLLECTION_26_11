"""Automatic Excel template structure inspector (metadata, X/Y columns, formula tables)."""

from datetime import datetime, timezone
import math
import re

from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.cell import range_boundaries

from src.excel_safety import safe_load_workbook

MAX_INSPECT_ROWS = 500
MAX_INSPECT_COLS = 80
VALID_AXES = frozenset({"X", "Y", "FORMULA", "IGNORE"})
VALID_TABLE_TYPES = frozenset({"data_table", "formula_table", "ignore"})
SUMMARY_ROW_PREFIXES = frozenset({
    "min",
    "max",
    "ave",
    "avg",
    "average",
    "mean",
    "std",
    "stdev",
    "sd",
    "ppk",
    "cpk",
    "cp",
    "total",
    "sum",
    "count",
    "summary",
    "judge",
    "verdict",
    "pass/fail",
})
X_COLUMN_KEYWORDS = frozenset({
    "no",
    "no.",
    "id",
    "lot",
    "lot_id",
    "run",
    "run_id",
    "wafer",
    "wafer_id",
    "strip",
    "strip_id",
    "unit",
    "unit_id",
    "die",
    "die_id",
    "wire",
    "point",
    "point_id",
    "sample",
    "sample_no",
    "site",
    "pos",
    "position",
    "position_id",
    "location",
    "channel",
    "ch",
    "side",
    "index",
    "time",
    "date",
    "part",
    "item",
})
IGNORE_COLUMN_KEYWORDS = frozenset({
    "remark",
    "remarks",
    "note",
    "notes",
    "comment",
    "comments",
    "photo",
    "photos",
    "image",
    "images",
})
METADATA_KEYWORDS = (
    "lot",
    "product",
    "package",
    "device",
    "wafer",
    "laserscribe",
    "machine",
    "equipment",
    "operator",
    "date",
    "build",
    "recipe",
    "inspector",
    "blade",
    "thicness",
    "thickness",
    "length",
    "width",
    "height",
    "scribe",
    "peeling",
    "spec",
    "usl",
    "lsl",
    "target",
    "remain",
    "customer",
    "part",
    "rev",
    "program",
    "station",
    "tester",
)


def _is_image_sheet_title(title):
    return str(title or "").strip().casefold() in {"images", "photo", "photos"}


def _is_formula(value):
    return isinstance(value, str) and value.lstrip().startswith("=")


def _is_numeric_like(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or text.startswith("="):
        return False
    try:
        float(text)
        return True
    except ValueError:
        return False


def _cell_ref(row, col):
    return f"{get_column_letter(col)}{row}"


def _build_merge_lookup(ws, max_row, max_col):
    lookup = {}
    for merged_range in ws.merged_cells.ranges:
        min_col = max(1, merged_range.min_col)
        max_c = min(max_col, merged_range.max_col)
        min_row = max(1, merged_range.min_row)
        max_r = min(max_row, merged_range.max_row)
        anchor_val = ws.cell(merged_range.min_row, merged_range.min_col).value
        for r in range(min_row, max_r + 1):
            for c in range(min_col, max_c + 1):
                lookup[(r, c)] = (anchor_val, min_row, max_r, min_col, max_c)
    return lookup


def _raw_cell(ws, r, c):
    val = ws.cell(r, c).value
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    return val


def _display_header_cell(ws, merge_lookup, r, c):
    val = _raw_cell(ws, r, c)
    if val != "":
        return str(val)
    merged = merge_lookup.get((r, c))
    if merged:
        anchor_val = merged[0]
        if anchor_val is not None:
            text = str(anchor_val).strip()
            if text:
                return text
    return ""


def _row_has_summary_prefix(ws, r, cols, allow_label_only=False):
    first = _raw_cell(ws, r, cols[0]) if cols else ""
    if not isinstance(first, str) or not first or first.startswith("="):
        return False
    token = re.sub(r"[^a-z0-9/]+", "", first.strip().lower())
    if token not in SUMMARY_ROW_PREFIXES:
        return False
    if allow_label_only and all(_raw_cell(ws, r, c) == "" for c in cols[1:]):
        return True
    return any(_is_formula(_raw_cell(ws, r, c)) or _is_numeric_like(_raw_cell(ws, r, c)) for c in cols[1:])


def _find_contiguous_bands(ws, max_row, max_col, merge_lookup=None):
    active_cols = []
    for c in range(1, max_col + 1):
        has_raw = any(_raw_cell(ws, r, c) != "" for r in range(1, max_row + 1))
        has_merge = bool(merge_lookup) and any((r, c) in merge_lookup for r in range(1, max_row + 1))
        if has_raw or has_merge:
            active_cols.append(c)
    if not active_cols:
        return []
    bands = []
    start_c = active_cols[0]
    prev_c = active_cols[0]
    for c in active_cols[1:]:
        if c == prev_c + 1:
            prev_c = c
        else:
            bands.append((start_c, prev_c))
            start_c = c
            prev_c = c
    bands.append((start_c, prev_c))
    return bands


def _find_vertical_blocks(ws, start_c, end_c, max_row, merge_lookup=None):
    blocks = []
    cols = list(range(start_c, end_c + 1))
    current_rows = []
    in_summary = False
    for r in range(1, max_row + 1):
        non_empty = any(
            _raw_cell(ws, r, c) != "" or (bool(merge_lookup) and (r, c) in merge_lookup and _display_header_cell(ws, merge_lookup, r, c) != "")
            for c in cols
        )
        if not non_empty:
            if current_rows:
                blocks.append((current_rows[0], current_rows[-1], in_summary))
                current_rows = []
                in_summary = False
            continue
        row_is_summary = _row_has_summary_prefix(ws, r, cols, allow_label_only=in_summary)
        if not current_rows:
            current_rows = [r]
            in_summary = row_is_summary
            continue
        if row_is_summary and not in_summary:
            blocks.append((current_rows[0], current_rows[-1], False))
            current_rows = [r]
            in_summary = True
            continue
        if in_summary and not row_is_summary:
            first_text = str(_raw_cell(ws, r, cols[0]) or "")
            if first_text and not _is_formula(first_text) and not _is_numeric_like(first_text):
                blocks.append((current_rows[0], current_rows[-1], True))
                current_rows = [r]
                in_summary = False
                continue
        current_rows.append(r)
    if current_rows:
        blocks.append((current_rows[0], current_rows[-1], in_summary))
    return blocks


def _split_block_subbands(ws, start_r, end_r, start_c, end_c, merge_lookup):
    """Split a vertical block horizontally if entire columns inside start_r..end_r are blank."""
    active_cols = []
    for c in range(start_c, end_c + 1):
        has_val = any(
            _raw_cell(ws, r, c) != "" or (r, c) in merge_lookup and _display_header_cell(ws, merge_lookup, r, c) != ""
            for r in range(start_r, end_r + 1)
        )
        if has_val:
            active_cols.append(c)
    if not active_cols:
        return []
    subbands = []
    s_c = active_cols[0]
    p_c = active_cols[0]
    for c in active_cols[1:]:
        if c == p_c + 1:
            p_c = c
        else:
            subbands.append((s_c, p_c))
            s_c = c
            p_c = c
    subbands.append((s_c, p_c))
    return subbands


def _looks_like_metadata_block(ws, start_r, end_r, start_c, end_c, merge_lookup=None):
    width = end_c - start_c + 1
    height = end_r - start_r + 1
    if width > 6 or height > 20 or start_r < 1:
        return False
    rows = list(range(start_r, end_r + 1))
    cols = list(range(start_c, end_c + 1))
    if height < 2:
        # Single row key:value pair (require metadata keyword or colon and narrow width)
        first = _raw_cell(ws, start_r, start_c)
        if not isinstance(first, str) or _is_formula(first) or _is_numeric_like(first) or width > 3:
            return False
        low = first.lower()
        return any(k in low for k in METADATA_KEYWORDS) or ":" in low

    # Check if rows look like a tabular dataset (multiple text headers top, numbers/formulas/merges below)
    top_text_cols = sum(
        1
        for c in cols
        if isinstance(_raw_cell(ws, start_r, c), str)
        and _raw_cell(ws, start_r, c) != ""
        and not _is_formula(_raw_cell(ws, start_r, c))
        and not _is_numeric_like(_raw_cell(ws, start_r, c))
    )
    second_has_numbers = any(
        _is_numeric_like(_raw_cell(ws, start_r + 1, c)) or _is_formula(_raw_cell(ws, start_r + 1, c))
        for c in cols
    )
    if top_text_cols >= 2 and second_has_numbers:
        return False
    if merge_lookup and top_text_cols >= 3:
        has_table_header_merge = any(
            (start_r, c) in merge_lookup
            and (
                merge_lookup[(start_r, c)][2] > merge_lookup[(start_r, c)][1]
                or merge_lookup[(start_r, c)][4] > merge_lookup[(start_r, c)][3]
            )
            for c in cols
        )
        if has_table_header_merge:
            return False

    label_hits = 0
    non_empty_first = 0
    for r in rows:
        left_val = _raw_cell(ws, r, start_c)
        if left_val == "":
            continue
        non_empty_first += 1
        if isinstance(left_val, str) and not _is_formula(left_val) and not _is_numeric_like(left_val):
            low = left_val.lower()
            has_right_value = any(_raw_cell(ws, r, c) != "" for c in cols[1:])
            has_meta_label = any(k in low for k in METADATA_KEYWORDS) or ":" in low
            if has_right_value and (has_meta_label or (height <= 8 and r > start_r)):
                label_hits += 1
            elif not has_right_value and width <= 4 and top_text_cols < 2 and has_meta_label:
                label_hits += 1
    if non_empty_first == 0:
        return False
    # Do not confuse a summary block (`Min/Max/Ave/Std`) with metadata
    if _row_has_summary_prefix(ws, start_r, cols):
        return False
    return label_hits >= max(1, non_empty_first // 2 + (1 if non_empty_first > 2 else 0))


def _extract_metadata_items(ws, start_r, end_r, start_c, end_c):
    items = []
    cols = list(range(start_c, end_c + 1))
    for r in range(start_r, end_r + 1):
        key_val = _raw_cell(ws, r, start_c)
        if not isinstance(key_val, str) or not key_val or _is_formula(key_val) or _is_numeric_like(key_val):
            continue
        value_cell = ""
        formula_cell = ""
        has_formula = False
        for c in cols[1:]:
            val = _raw_cell(ws, r, c)
            if val != "":
                if _is_formula(val):
                    if not formula_cell:
                        formula_cell = _cell_ref(r, c)
                    has_formula = True
                elif not value_cell:
                    value_cell = _cell_ref(r, c)
        if not value_cell and len(cols) > 1:
            value_cell = _cell_ref(r, cols[1])
        items.append({
            "key": key_val[:120],
            "cell": _cell_ref(r, start_c),
            "valueCell": value_cell,
            "formulaCell": formula_cell,
            "hasFormula": has_formula,
        })
    return items


def _detect_header_row_count(ws, merge_lookup, start_r, end_r, cols, is_summary_block):
    if is_summary_block and _row_has_summary_prefix(ws, start_r, cols):
        return 0
    header_rows = 0
    limit = min(end_r, start_r + 3)
    for r in range(start_r, limit + 1):
        raw_vals = [_raw_cell(ws, r, c) for c in cols]
        non_empty = [v for v in raw_vals if v != ""]
        if not non_empty:
            break
        has_formula_or_num = any(_is_formula(v) or _is_numeric_like(v) for v in non_empty)
        if has_formula_or_num:
            break
        # Check whether merged cells span downward from this row
        header_rows += 1
        has_header_below = r < limit and any(
            isinstance(_raw_cell(ws, r + 1, c), str)
            and _raw_cell(ws, r + 1, c) != ""
            and not _is_formula(_raw_cell(ws, r + 1, c))
            and not _is_numeric_like(_raw_cell(ws, r + 1, c))
            for c in cols
        )
        if not has_header_below and not any(
            (r, c) in merge_lookup and merge_lookup[(r, c)][2] > r
            for c in cols
        ):
            break
    if not is_summary_block:
        span = end_r - start_r + 1
        if start_r == end_r and header_rows == 1 and len(cols) >= 2:
            text_cols = sum(
                1
                for c in cols
                if isinstance(_raw_cell(ws, start_r, c), str)
                and _raw_cell(ws, start_r, c) != ""
                and not _is_formula(_raw_cell(ws, start_r, c))
                and not _is_numeric_like(_raw_cell(ws, start_r, c))
            )
            if text_cols >= 2:
                return 1
        if start_r < end_r and header_rows == span and len(cols) >= 2:
            has_vertical_merge = any(
                (r, c) in merge_lookup and merge_lookup[(r, c)][2] > merge_lookup[(r, c)][1]
                for r in range(start_r, end_r + 1)
                for c in cols
            )
            if has_vertical_merge:
                return header_rows
    return min(header_rows, max(0, end_r - start_r))


def _classify_column_axis(label, col_offset, formula_cells, total_cells):
    label_parts = [part.strip() for part in str(label or "").split(" - ") if part.strip()]
    leaf_label = label_parts[-1] if label_parts else str(label or "")
    leaf_tokens = [
        t.rstrip(".") if t != "no." else t
        for t in re.split(r"[^a-z0-9.]+", leaf_label.lower())
        if t
    ]
    all_tokens = [
        t.rstrip(".") if t != "no." else t
        for t in re.split(r"[^a-z0-9.]+", str(label or "").lower())
        if t
    ]
    if any(t in IGNORE_COLUMN_KEYWORDS for t in leaf_tokens):
        return "IGNORE"
    if total_cells > 0 and formula_cells * 2 >= total_cells:
        return "FORMULA"
    if any(t in X_COLUMN_KEYWORDS for t in leaf_tokens):
        return "X"
    if col_offset == 0 and any(t in {"no", "no.", "id", "index", "sample"} for t in all_tokens):
        return "X"
    return "Y"


def _build_table_descriptor(ws, merge_lookup, start_r, end_r, start_c, end_c, is_summary_block, table_index, ignore_sample_values=True):
    del ignore_sample_values  # classification uses structure/labels/formulas, ignoring numeric values
    cols = list(range(start_c, end_c + 1))
    header_count = _detect_header_row_count(ws, merge_lookup, start_r, end_r, cols, is_summary_block)
    header_rows = list(range(start_r, start_r + header_count))
    data_start_r = start_r + header_count
    data_rows = list(range(data_start_r, end_r + 1))

    # Build column labels from multi-row headers (deduplicating repeated parent merge text)
    col_descriptors = []
    total_formula_cells = 0
    total_non_empty_data_cells = 0
    sample_formulas = []

    for col_offset, c in enumerate(cols):
        parts = []
        for hr in header_rows:
            text = _display_header_cell(ws, merge_lookup, hr, c)
            if text and (not parts or parts[-1] != text):
                parts.append(text)
        label = " - ".join(parts) if parts else f"Column {get_column_letter(c)}"

        col_formulas = 0
        col_non_empty = 0
        for dr in data_rows:
            val = _raw_cell(ws, dr, c)
            if val != "":
                col_non_empty += 1
                total_non_empty_data_cells += 1
                if _is_formula(val):
                    col_formulas += 1
                    total_formula_cells += 1
                    if len(sample_formulas) < 5:
                        sample_formulas.append(f"{_cell_ref(dr, c)}: {str(val)[:60]}")

        axis = _classify_column_axis(label, col_offset, col_formulas, col_non_empty)
        col_descriptors.append({
            "column": get_column_letter(c),
            "label": label[:160],
            "axis": axis,
            "formulaCount": col_formulas,
        })

    is_formula_table = is_summary_block or (
        total_non_empty_data_cells > 0 and total_formula_cells * 2 >= total_non_empty_data_cells
    )
    title = ""
    if header_rows:
        first_row_texts = []
        for c in cols:
            text = _display_header_cell(ws, merge_lookup, header_rows[0], c)
            if text and text not in first_row_texts:
                first_row_texts.append(text)
        title = " / ".join(first_row_texts[:3])[:120]
    if not title:
        title = (
            f"Summary Statistics ({_cell_ref(start_r, start_c)}:{_cell_ref(end_r, end_c)})"
            if is_summary_block
            else f"Table {table_index}"
        )

    return {
        "tableId": f"TBL-{table_index}",
        "title": title,
        "range": f"{_cell_ref(start_r, start_c)}:{_cell_ref(end_r, end_c)}",
        "tableType": "formula_table" if is_formula_table else "data_table",
        "headerRows": header_count,
        "dataRowCount": len(data_rows),
        "formulaCount": total_formula_cells,
        "sampleFormulas": sample_formulas,
        "columns": col_descriptors,
    }


def _recompute_summary(sheets):
    metadata_count = 0
    data_table_count = 0
    formula_table_count = 0
    x_count = 0
    y_count = 0
    for sheet in sheets:
        metadata_count += len(sheet.get("metadata") or [])
        for tbl in (sheet.get("tables") or []) + (sheet.get("formulaTables") or []):
            ttype = tbl.get("tableType")
            if ttype == "data_table":
                data_table_count += 1
                for col in tbl.get("columns") or []:
                    if col.get("axis") == "X":
                        x_count += 1
                    elif col.get("axis") == "Y":
                        y_count += 1
            elif ttype == "formula_table":
                formula_table_count += 1
    return {
        "sheetCount": len(sheets),
        "metadataCount": metadata_count,
        "dataTableCount": data_table_count,
        "formulaTableCount": formula_table_count,
        "xColumnCount": x_count,
        "yColumnCount": y_count,
    }


def inspect_excel_template(file_path, ignore_sample_values=True, allow_macros=None):
    """Inspect an Excel template to detect metadata, X/Y columns, and formula tables."""
    wb = safe_load_workbook(
        file_path,
        data_only=False,
        read_only=False,
        allow_macros=allow_macros,
    )
    try:
        sheets = []
        for ws in wb.worksheets:
            if ws.title.startswith("_"):
                continue
            if _is_image_sheet_title(ws.title):
                sheets.append({
                    "sheetName": ws.title,
                    "sheetType": "image_sheet",
                    "metadata": [],
                    "tables": [],
                    "formulaTables": [],
                })
                continue

            max_row = min(ws.max_row or 0, MAX_INSPECT_ROWS)
            max_col = min(ws.max_column or 0, MAX_INSPECT_COLS)
            merge_lookup = _build_merge_lookup(ws, max_row, max_col) if max_row and max_col else {}
            bands = _find_contiguous_bands(ws, max_row, max_col, merge_lookup=merge_lookup)

            metadata = []
            data_tables = []
            formula_tables = []
            table_counter = 1

            for start_c, end_c in bands:
                blocks = _find_vertical_blocks(ws, start_c, end_c, max_row, merge_lookup=merge_lookup)
                for start_r, end_r, is_summary in blocks:
                    for sub_start_c, sub_end_c in _split_block_subbands(ws, start_r, end_r, start_c, end_c, merge_lookup):
                        if not is_summary and _looks_like_metadata_block(
                            ws, start_r, end_r, sub_start_c, sub_end_c, merge_lookup=merge_lookup
                        ):
                            extracted = _extract_metadata_items(ws, start_r, end_r, sub_start_c, sub_end_c)
                            if extracted:
                                metadata.extend(extracted)
                                continue
                        descriptor = _build_table_descriptor(
                            ws,
                            merge_lookup,
                            start_r,
                            end_r,
                            sub_start_c,
                            sub_end_c,
                            is_summary,
                            table_counter,
                            ignore_sample_values=ignore_sample_values,
                        )
                        table_counter += 1
                        if descriptor["tableType"] == "formula_table":
                            formula_tables.append(descriptor)
                        else:
                            data_tables.append(descriptor)

            sheets.append({
                "sheetName": ws.title,
                "sheetType": "data_sheet",
                "metadata": metadata,
                "tables": data_tables,
                "formulaTables": formula_tables,
            })

        return {
            "version": 1,
            "inspectedAtUtc": datetime.now(timezone.utc).isoformat(),
            "summary": _recompute_summary(sheets),
            "sheets": sheets,
        }
    finally:
        wb.close()


def _safe_nonneg_int(value):
    try:
        return max(0, int(value or 0))
    except (ValueError, TypeError, OverflowError):
        return 0


def _sanitize_table_list(raw_tables, default_type):
    if not isinstance(raw_tables, list):
        return []
    cleaned = []
    for index, raw in enumerate(raw_tables[:40], start=1):
        if not isinstance(raw, dict):
            continue
        table_type = str(raw.get("tableType") or default_type).strip()
        if table_type not in VALID_TABLE_TYPES:
            table_type = default_type
        cols = []
        for col in (raw.get("columns") or [])[:80]:
            if not isinstance(col, dict):
                continue
            axis = str(col.get("axis") or "Y").strip().upper()
            if axis not in VALID_AXES:
                axis = "Y"
            cols.append({
                "column": str(col.get("column") or "").strip()[:12],
                "label": str(col.get("label") or "").strip()[:160],
                "axis": axis,
                "formulaCount": _safe_nonneg_int(col.get("formulaCount")),
            })
        cleaned.append({
            "tableId": str(raw.get("tableId") or f"TBL-{index}").strip()[:32],
            "title": str(raw.get("title") or "").strip()[:120],
            "range": str(raw.get("range") or "").strip()[:32],
            "tableType": table_type,
            "headerRows": _safe_nonneg_int(raw.get("headerRows")),
            "dataRowCount": _safe_nonneg_int(raw.get("dataRowCount")),
            "formulaCount": _safe_nonneg_int(raw.get("formulaCount")),
            "sampleFormulas": [str(f)[:80] for f in (raw.get("sampleFormulas") or [])[:5]],
            "columns": cols,
        })
    return cleaned


def sanitize_inspection_override(raw_inspection):
    """Validate and normalize user-edited template inspection metadata."""
    if not isinstance(raw_inspection, dict):
        raise ValueError("Inspection payload must be a JSON object.")
    raw_sheets = raw_inspection.get("sheets")
    if not isinstance(raw_sheets, list):
        raise ValueError("Inspection sheets must be a list.")

    cleaned_sheets = []
    for raw_sheet in raw_sheets[:30]:
        if not isinstance(raw_sheet, dict):
            continue
        sheet_name = str(raw_sheet.get("sheetName") or "").strip()[:80]
        if not sheet_name:
            continue
        sheet_type = str(raw_sheet.get("sheetType") or "data_sheet").strip()
        if sheet_type not in {"data_sheet", "image_sheet"}:
            sheet_type = "data_sheet"
        metadata_items = []
        for item in (raw_sheet.get("metadata") or [])[:60]:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()[:120]
            if not key:
                continue
            metadata_items.append({
                "key": key,
                "cell": str(item.get("cell") or "").strip()[:16],
                "valueCell": str(item.get("valueCell") or "").strip()[:16],
                "formulaCell": str(item.get("formulaCell") or "").strip()[:16],
                "hasFormula": bool(item.get("hasFormula")),
            })
        all_tables = _sanitize_table_list(raw_sheet.get("tables"), "data_table") + _sanitize_table_list(
            raw_sheet.get("formulaTables"),
            "formula_table",
        )
        data_tables = [t for t in all_tables if t["tableType"] != "formula_table"]
        formula_tables = [t for t in all_tables if t["tableType"] == "formula_table"]
        cleaned_sheets.append({
            "sheetName": sheet_name,
            "sheetType": sheet_type,
            "metadata": metadata_items,
            "tables": data_tables,
            "formulaTables": formula_tables,
        })

    return {
        "version": 1,
        "inspectedAtUtc": datetime.now(timezone.utc).isoformat(),
        "summary": _recompute_summary(cleaned_sheets),
        "sheets": cleaned_sheets,
    }


def _norm_lookup_key(value):
    return re.sub(r"[^A-Z0-9]+", "_", str(value or "").strip().upper()).strip("_")


def _to_finite_float(value):
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def _match_request_item(label, normalized_items):
    if not normalized_items or not label:
        return {}
    raw_parts = [p.strip() for p in str(label).split(" - ") if p.strip()]
    candidates = [str(label).strip()]
    if raw_parts:
        candidates.append(raw_parts[-1])
    expanded = []
    for cand in candidates:
        expanded.append(cand)
        stripped = re.sub(r"\s*[\(\[].*?[\)\]]\s*$", "", cand).strip()
        if stripped and stripped != cand:
            expanded.append(stripped)
    for cand in expanded:
        upper = cand.upper()
        if upper in normalized_items:
            return normalized_items[upper]
        norm = _norm_lookup_key(cand)
        if norm and norm in normalized_items:
            return normalized_items[norm]
    return {}


def _is_row_summary_footer(ws, r, table_cols):
    for c in table_cols[:2]:
        val = _raw_cell(ws, r, c)
        if val == "":
            continue
        if isinstance(val, str) and not _is_formula(val) and not _is_numeric_like(val):
            token = re.sub(r"[^a-z0-9/]+", "", val.strip().lower())
            if token in SUMMARY_ROW_PREFIXES:
                return True
        return False
    return False


def _read_x_cell_value(ws, merge_lookup, r, c):
    val = ws.cell(r, c).value
    if val is None or (isinstance(val, str) and not val.strip()):
        merged = merge_lookup.get((r, c))
        if merged:
            val = merged[0]
    if val is None:
        return None
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped else None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    if hasattr(val, "strftime"):
        return val.strftime("%Y-%m-%d %H:%M") if getattr(val, "hour", 0) or getattr(val, "minute", 0) else val.strftime("%Y-%m-%d")
    return val


def _build_saved_override_maps(saved_inspection):
    sheet_overrides = {}
    if not isinstance(saved_inspection, dict):
        return sheet_overrides
    for raw_sheet in saved_inspection.get("sheets") or []:
        if not isinstance(raw_sheet, dict):
            continue
        sheet_name = str(raw_sheet.get("sheetName") or "").strip()
        if not sheet_name:
            continue
        excluded_ranges = set()
        for ft in raw_sheet.get("formulaTables") or []:
            if isinstance(ft, dict) and ft.get("range"):
                excluded_ranges.add(str(ft["range"]).strip().upper())
        range_col_axes = {}
        label_axes = {}
        col_axes = {}
        for tbl in raw_sheet.get("tables") or []:
            if not isinstance(tbl, dict):
                continue
            tbl_range = str(tbl.get("range") or "").strip().upper()
            tbl_type = str(tbl.get("tableType") or "data_table").strip()
            if tbl_type in {"formula_table", "ignore"} and tbl_range:
                excluded_ranges.add(tbl_range)
                continue
            for col in tbl.get("columns") or []:
                if not isinstance(col, dict):
                    continue
                axis = str(col.get("axis") or "").strip().upper()
                if axis not in VALID_AXES:
                    continue
                col_letter = str(col.get("column") or "").strip().upper()
                norm_label = _norm_lookup_key(col.get("label"))
                if tbl_range and col_letter:
                    range_col_axes[(tbl_range, col_letter)] = axis
                if col_letter:
                    col_axes[col_letter] = None if col_letter in col_axes and col_axes[col_letter] != axis else axis
                if norm_label:
                    label_axes[norm_label] = None if norm_label in label_axes and label_axes[norm_label] != axis else axis
        sheet_overrides[sheet_name] = {
            "excludedRanges": excluded_ranges,
            "rangeColAxes": range_col_axes,
            "colAxes": {k: v for k, v in col_axes.items() if v},
            "labelAxes": {k: v for k, v in label_axes.items() if v},
        }
    return sheet_overrides


def extract_auto_analysis_sheets(
    file_path,
    item_by_header=None,
    saved_inspection=None,
    allow_macros=None,
):
    """Extract chart-ready X/Y series from detected data tables without _AnalysisConfig."""
    live_inspection = inspect_excel_template(file_path, allow_macros=allow_macros)
    override_maps = _build_saved_override_maps(saved_inspection)
    normalized_items = {}
    for key, item in (item_by_header or {}).items():
        if not key:
            continue
        upper = str(key).strip().upper()
        normalized_items.setdefault(upper, item)
        norm = _norm_lookup_key(key)
        if norm:
            normalized_items.setdefault(norm, item)

    wb = safe_load_workbook(
        file_path,
        data_only=True,
        read_only=False,
        allow_macros=allow_macros,
    )
    sheets = []
    try:
        for sheet_info in live_inspection.get("sheets") or []:
            sheet_name = sheet_info.get("sheetName") or ""
            if (
                not sheet_name
                or sheet_name.startswith("_")
                or sheet_info.get("sheetType") == "image_sheet"
                or sheet_name not in wb.sheetnames
            ):
                continue
            ws = wb[sheet_name]
            max_row = min(ws.max_row or 0, MAX_INSPECT_ROWS)
            max_col = min(ws.max_column or 0, MAX_INSPECT_COLS)
            if max_row < 1 or max_col < 1:
                continue
            merge_lookup = _build_merge_lookup(ws, max_row, max_col)
            sheet_ov = override_maps.get(sheet_name, {})
            excluded_ranges = sheet_ov.get("excludedRanges") or set()
            range_col_axes = sheet_ov.get("rangeColAxes") or {}
            col_axes = sheet_ov.get("colAxes") or {}
            label_axes = sheet_ov.get("labelAxes") or {}

            raw_tables = sheet_info.get("tables") or []
            table_outputs = []
            label_counts = {}

            for tbl in raw_tables:
                tbl_range = str(tbl.get("range") or "").strip()
                if not tbl_range or tbl_range.upper() in excluded_ranges:
                    continue
                try:
                    start_c, start_r, end_c, end_r = range_boundaries(tbl_range)
                except ValueError:
                    continue
                header_rows = max(0, int(tbl.get("headerRows") or 0))
                data_start_r = start_r + header_rows
                if data_start_r > end_r:
                    continue

                table_cols = list(range(start_c, end_c + 1))
                data_rows = [
                    r for r in range(data_start_r, min(end_r, max_row) + 1)
                    if not _is_row_summary_footer(ws, r, table_cols)
                ]
                if not data_rows:
                    continue

                resolved_cols = []
                for idx, col in enumerate(tbl.get("columns") or []):
                    col_letter = str(col.get("column") or "").strip().upper()
                    try:
                        c_idx = column_index_from_string(col_letter) if col_letter else (start_c + idx)
                    except ValueError:
                        c_idx = start_c + idx
                    if c_idx > max_col:
                        continue
                    label = str(col.get("label") or f"Column {get_column_letter(c_idx)}").strip()
                    norm_label = _norm_lookup_key(label)
                    explicit_axis = (
                        range_col_axes.get((tbl_range.upper(), col_letter))
                        or label_axes.get(norm_label)
                        or col_axes.get(col_letter)
                    )
                    effective_axis = explicit_axis or str(col.get("axis") or "Y").upper()

                    num_by_row = {}
                    text_vals = []
                    for dr in data_rows:
                        raw_val = _raw_cell(ws, dr, c_idx)
                        num = _to_finite_float(raw_val)
                        if num is not None:
                            num_by_row[dr] = num
                        elif isinstance(raw_val, str) and raw_val and not raw_val.startswith("="):
                            text_vals.append(raw_val)

                    # Auto-promote non-numeric categorical text columns to X grouping axes.
                    if effective_axis == "Y" and not num_by_row and text_vals:
                        avg_len = sum(len(t) for t in text_vals) / len(text_vals)
                        max_len = max(len(t) for t in text_vals)
                        if avg_len <= 40 and max_len <= 64:
                            effective_axis = "X"

                    resolved_cols.append({
                        "colIdx": c_idx,
                        "label": label,
                        "axis": effective_axis,
                        "numByRow": num_by_row,
                    })

                x_cols = [c for c in resolved_cols if c["axis"] == "X"][:6]
                y_cols = [c for c in resolved_cols if c["axis"] == "Y" and c["numByRow"]]
                if not y_cols:
                    continue

                x_axis_meta = [
                    {"column": x_col["label"], "level": level}
                    for level, x_col in enumerate(x_cols, start=1)
                ]
                tbl_title = str(tbl.get("title") or tbl.get("tableId") or "").strip()

                for y_col in y_cols:
                    label_key = y_col["label"].strip().upper()
                    label_counts[label_key] = label_counts.get(label_key, 0) + 1

                    numeric_values = []
                    x_values = []
                    x_hierarchy_values = []
                    for dr in data_rows:
                        num = y_col["numByRow"].get(dr)
                        if num is None:
                            continue
                        numeric_values.append(num)
                        if x_cols:
                            hier = [_read_x_cell_value(ws, merge_lookup, dr, xc["colIdx"]) for xc in x_cols]
                            x_values.append(hier[0])
                            x_hierarchy_values.append(hier)

                    item = _match_request_item(y_col["label"], normalized_items)
                    lsl = _to_finite_float(item.get("lsl"))
                    usl = _to_finite_float(item.get("usl"))
                    target = item.get("target")
                    if isinstance(target, str):
                        target = target.strip()
                    if target in (None, ""):
                        target = None
                    else:
                        num_target = _to_finite_float(target)
                        target = num_target if num_target is not None else str(target)
                    out_of_spec = sum(
                        (lsl is not None and value < lsl)
                        or (usl is not None and value > usl)
                        for value in numeric_values
                    )
                    table_outputs.append((
                        tbl_title,
                        y_col["label"],
                        {
                            "header": y_col["label"],
                            "dataCode": item.get("data_code"),
                            "dataName": item.get("data_name"),
                            "unit": item.get("standard_unit"),
                            "lsl": lsl,
                            "target": target,
                            "usl": usl,
                            "values": numeric_values,
                            "xValues": x_values,
                            "xHierarchyValues": x_hierarchy_values,
                            "xAxes": x_axis_meta if x_cols else [],
                            "role": "Y_AXIS",
                            "groupBy": None,
                            "trendOrder": None,
                            "outOfSpec": out_of_spec,
                        },
                    ))

            sheet_columns = []
            for tbl_title, raw_label, col_payload in table_outputs:
                if (
                    len(raw_tables) > 1
                    and tbl_title
                    and label_counts.get(raw_label.strip().upper(), 0) > 1
                ):
                    col_payload["header"] = f"{tbl_title} — {raw_label}"
                sheet_columns.append(col_payload)

            if sheet_columns:
                sheets.append({
                    "name": sheet_name,
                    "columns": sheet_columns,
                })
    finally:
        wb.close()
    return sheets
