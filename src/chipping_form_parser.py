"""Header-driven fixed-form parser and template registry for Chipping Excel workbooks."""

import hashlib
import math
import os
from pathlib import Path
import re
import threading
from urllib.parse import quote
import uuid

from src.database import get_application_root
from src.fixed_template_assets import (
    get_embedded_template_bytes,
    has_embedded_template,
)
from src.process_template_engine import is_image_sheet

FIXED_TEMPLATES_DIR = Path(__file__).resolve().parent / "fixed_templates"
_TEMPLATE_MATERIALIZE_LOCK = threading.RLock()

FIXED_TEMPLATE_PROFILES = {
    "CHIPPING_STANDARD": {
        "code": "CHIPPING_STANDARD",
        "label": "Chipping Standard (Backside: Thickness only)",
        "fileName": "Chipping_Standard_Template.xlsx",
        "assetPath": FIXED_TEMPLATES_DIR / "CHIPPING_STANDARD.xlsx",
        "expectedBacksideMetrics": ["THICKNESS"],
    },
    "CHIPPING_BACKSIDE_LENGTH": {
        "code": "CHIPPING_BACKSIDE_LENGTH",
        "label": "Chipping Extended (Backside: Thickness & Length)",
        "fileName": "Chipping_Backside_Length_Template.xlsx",
        "assetPath": FIXED_TEMPLATES_DIR / "CHIPPING_BACKSIDE_LENGTH.xlsx",
        "expectedBacksideMetrics": ["THICKNESS", "LENGTH"],
    },
}

_METRIC_DEFINITIONS = (
    {
        "key": "TOP_SIDE_CHIPPING",
        "dataCode": "TOP_SIDE_CHIPPING",
        "dataName": "Top Side Chipping",
        "unit": "um",
        "aliases": ("TOP_SIDE_CHIPPING", "TOP SIDE CHIPPING", "TOP_CHIPPING"),
        "formSpecKey": "bladeThickness",
    },
    {
        "key": "BACK_SIDE_CHIPPING",
        "dataCode": "BACK_SIDE_CHIPPING",
        "dataName": "Back Side Chipping (Thickness)",
        "unit": "um",
        "aliases": (
            "BACK_SIDE_CHIPPING",
            "BACK SIDE CHIPPING",
            "BACK_SIDE_CHIPPING_THICKNESS",
            "BACK SIDE CHIPPING THICKNESS",
        ),
        "formSpecKey": "dieHeight",
    },
    {
        "key": "BACK_SIDE_CHIPPING_LENGTH",
        "dataCode": "BACK_SIDE_CHIPPING_LENGTH",
        "dataName": "Back Side Chipping (Length)",
        "unit": "um",
        "aliases": (
            "BACK_SIDE_CHIPPING_LENGTH",
            "BACK SIDE CHIPPING LENGTH",
            "BACKSIDE_LENGTH",
        ),
        "formSpecKey": "dieLength",
    },
    {
        "key": "WALL_SIDE_CHIPPING",
        "dataCode": "SIDEWALL_CHIPPING",
        "dataName": "Side Wall Chipping",
        "unit": "um",
        "aliases": (
            "SIDEWALL_CHIPPING",
            "WALL_SIDE_CHIPPING",
            "SIDE WALL CHIPPING",
            "WALL SIDE CHIPPING",
        ),
        "formSpecKey": "dieHeight",
    },
    {
        "key": "KERF_WIDTH",
        "dataCode": "KERF_CHIPPING",
        "dataName": "Kerf Width",
        "unit": "um",
        "aliases": ("KERF_CHIPPING", "KERF_WIDTH", "KERF WIDTH", "KERF"),
        "formSpecKey": None,
    },
)

_FORM_METADATA_LABELS = {
    "BLADE THICNESS": ("bladeThickness", "Blade Thickness"),
    "BLADE THICKNESS": ("bladeThickness", "Blade Thickness"),
    "LENGTH": ("dieLength", "Length"),
    "WIDTH": ("dieWidth", "Width"),
    "HEIGHT": ("dieHeight", "Height"),
    "BACK METAL PEELING SQUARE": ("backMetalPeelingSquare", "Back Metal Peeling Square"),
    "SCRIBE LANE REMAIN": ("scribeLaneRemain", "Scribe Lane Remain"),
}


def materialize_fixed_template_path(profile_code):
    """Return disk template path, materializing from embedded payload in packaged runtimes."""
    code = str(profile_code or "").strip().upper()
    profile = FIXED_TEMPLATE_PROFILES.get(code)
    if profile is None:
        return None
    disk_path = FIXED_TEMPLATES_DIR / f"{code}.xlsx"
    if disk_path.is_file():
        return disk_path
    raw_bytes, expected_sha = get_embedded_template_bytes(code)
    if raw_bytes is None:
        return profile["assetPath"]
    target_dir = (get_application_root() / "storage" / "_fixed_templates").resolve()
    target_path = (target_dir / f"{code}.xlsx").resolve()
    if not target_path.is_relative_to(target_dir):
        raise ValueError(f"Unsafe materialized template path for {code}")
    with _TEMPLATE_MATERIALIZE_LOCK:
        if target_path.is_file():
            existing_sha = hashlib.sha256(target_path.read_bytes()).hexdigest()
            if existing_sha == expected_sha:
                return target_path
        target_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = target_dir / f"{code}.{uuid.uuid4().hex}.tmp"
        try:
            tmp_path.write_bytes(raw_bytes)
            os.replace(tmp_path, target_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    return target_path


def get_fixed_template_profile(profile_code):
    code = str(profile_code or "").strip().upper()
    profile = FIXED_TEMPLATE_PROFILES.get(code)
    if not profile:
        return None
    result = dict(profile)
    materialized = materialize_fixed_template_path(code)
    if materialized is not None:
        result["assetPath"] = materialized
    return result


def list_fixed_template_profiles():
    return [
        {
            "code": profile["code"],
            "label": profile["label"],
            "fileName": profile["fileName"],
            "available": bool(
                (FIXED_TEMPLATES_DIR / f"{profile['code']}.xlsx").is_file()
                or has_embedded_template(profile["code"])
            ),
        }
        for profile in FIXED_TEMPLATE_PROFILES.values()
    ]


def _norm_text(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().upper()


def _to_float(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    text = str(value).strip()
    if not text or text.startswith("#") or text.startswith("="):
        return None
    try:
        num = float(text)
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def _to_int_sample_no(value):
    num = _to_float(value)
    if num is None or not num.is_integer() or num < 1:
        return None
    return int(num)


def _merged_lookup(worksheet, min_row, max_row):
    merged_values = {}
    for cell_range in worksheet.merged_cells.ranges:
        if cell_range.max_row < min_row or cell_range.min_row > max_row:
            continue
        top_left_value = worksheet.cell(
            row=cell_range.min_row,
            column=cell_range.min_col,
        ).value
        for r in range(max(min_row, cell_range.min_row), min(max_row, cell_range.max_row) + 1):
            for c in range(cell_range.min_col, cell_range.max_col + 1):
                merged_values[(r, c)] = top_left_value
    return merged_values


def _header_cell(worksheet, merged_values, row, col):
    if (row, col) in merged_values:
        return merged_values[(row, col)]
    return worksheet.cell(row=row, column=col).value


def detect_chipping_worksheet(workbook):
    """Find the first data worksheet matching the fixed Chipping header structure."""
    for worksheet in workbook.worksheets:
        if worksheet.title.startswith("_") or is_image_sheet(worksheet.title):
            continue
        top_row = None
        has_top = False
        has_back = False
        for r, row in enumerate(
            worksheet.iter_rows(min_row=1, max_row=5, max_col=25, values_only=True),
            start=1,
        ):
            row_texts = [_norm_text(val) for val in row]
            if any("TOP SIDE CHIPPING" in text for text in row_texts):
                has_top = True
                if top_row is None:
                    top_row = r
            if any("BACK SIDE CHIPPING" in text for text in row_texts):
                has_back = True
        if has_top and has_back and top_row is not None:
            return worksheet, top_row
    return None, None


def _extract_primary_columns(worksheet, header_row):
    max_col = min(worksheet.max_column or 0, 25)
    merged = _merged_lookup(worksheet, header_row, header_row + 2)
    mapped = {}
    no_columns = []
    seen_top_section = False

    for col in range(1, max_col + 1):
        r1 = _norm_text(_header_cell(worksheet, merged, header_row, col))
        r2 = _norm_text(_header_cell(worksheet, merged, header_row + 1, col))
        r3 = _norm_text(_header_cell(worksheet, merged, header_row + 2, col))

        if seen_top_section and (r1 == "CHANNEL" or (
            "TOP SIDE CHIPPING" in r1
            and ("TOP_SIDE_CHIPPING", "CH1") in mapped
            and ("TOP_SIDE_CHIPPING", "CH2") in mapped
        )):
            break

        if r2 == "NO." or r3 == "NO.":
            no_columns.append(col)
            continue

        channel = None
        if r2 in ("CH1", "CH2"):
            channel = r2
        elif r3 in ("CH1", "CH2"):
            channel = r3

        if not channel:
            continue

        metric_key = None
        if "KERF" in r2 or "KERF" in r1:
            metric_key = "KERF_WIDTH"
        elif "TOP SIDE CHIPPING" in r1:
            metric_key = "TOP_SIDE_CHIPPING"
            seen_top_section = True
        elif "WALL SIDE CHIPPING" in r1 or "SIDE WALL CHIPPING" in r1:
            metric_key = "WALL_SIDE_CHIPPING"
        elif "BACK SIDE CHIPPING" in r1:
            metric_key = (
                "BACK_SIDE_CHIPPING_LENGTH"
                if "LENGTH" in r3
                else "BACK_SIDE_CHIPPING"
            )

        if metric_key and (metric_key, channel) not in mapped:
            mapped[(metric_key, channel)] = col

    return mapped, no_columns


def _extract_form_metadata(worksheet, start_row):
    max_row = min(worksheet.max_row or 0, start_row + 25)
    max_col = min(worksheet.max_column or 0, 30)
    metadata = {}
    for r in range(start_row, max_row + 1):
        for c in range(1, max_col):
            label_text = _norm_text(worksheet.cell(row=r, column=c).value)
            if label_text not in _FORM_METADATA_LABELS:
                continue
            key, display_label = _FORM_METADATA_LABELS[label_text]
            if key in metadata:
                continue
            raw_nominal = worksheet.cell(row=r, column=c + 1).value
            raw_ratio = worksheet.cell(row=r, column=c + 2).value if c + 2 <= max_col else None
            raw_limit = worksheet.cell(row=r, column=c + 3).value if c + 3 <= max_col else None
            nominal_num = _to_float(raw_nominal)
            ratio_num = _to_float(raw_ratio)
            limit_num = _to_float(raw_limit)
            if limit_num is None and nominal_num is not None and ratio_num is not None:
                limit_num = nominal_num * ratio_num
            metadata[key] = {
                "key": key,
                "label": display_label,
                "value": nominal_num if nominal_num is not None else (str(raw_nominal).strip() if raw_nominal is not None else ""),
                "ratio": ratio_num,
                "limit": limit_num,
            }
    return metadata


def _extract_photo_images(workbook, submission_id=None):
    photo_ws = next(
        (ws for ws in workbook.worksheets if ws.title.strip().upper() == "PHOTO"),
        None,
    )
    if photo_ws is None:
        return []
    merged = _merged_lookup(photo_ws, 1, 3)
    images = []
    for index, image in enumerate(getattr(photo_ws, "_images", [])):
        anchor_from = getattr(getattr(image, "anchor", None), "_from", None)
        row = anchor_from.row + 1 if anchor_from else None
        col = anchor_from.col + 1 if anchor_from else None
        r1 = str(_header_cell(photo_ws, merged, 1, col) or "").strip() if col else ""
        r2 = str(_header_cell(photo_ws, merged, 2, col) or "").strip() if col else ""
        r3 = str(_header_cell(photo_ws, merged, 3, col) or "").strip() if col else ""
        label_parts = [part for part in (r2 or r1, r3) if part]
        entry = {
            "sheetName": photo_ws.title,
            "index": index,
            "row": row,
            "column": col,
            "category": r2 or r1 or "Photo",
            "channel": r3 if r3.upper() in ("CH1", "CH2") else "",
            "label": " · ".join(label_parts) or f"Image {index + 1}",
            "width": getattr(image, "width", None),
            "height": getattr(image, "height", None),
        }
        if submission_id:
            entry["imageUrl"] = (
                f"/api/submissions/{quote(str(submission_id), safe='')}"
                f"/preview/images/{index}"
                f"?sheet={quote(photo_ws.title, safe='')}"
            )
        images.append(entry)
    images.sort(key=lambda item: (item["column"] or 999, item["row"] or 999, item["index"]))
    return images


def _compute_stats(samples):
    """samples: list of dicts {sampleNo, channel, value}."""
    values = [s["value"] for s in samples]
    count = len(values)
    if not count:
        return {
            "count": 0,
            "min": None,
            "max": None,
            "maxSampleNo": None,
            "maxChannel": None,
            "ave": None,
            "std": None,
        }
    min_val = min(values)
    max_sample = max(samples, key=lambda s: s["value"])
    ave_val = sum(values) / count
    std_val = (
        math.sqrt(sum((v - ave_val) ** 2 for v in values) / (count - 1))
        if count >= 2
        else None
    )
    return {
        "count": count,
        "min": min_val,
        "max": max_sample["value"],
        "maxSampleNo": max_sample["sampleNo"],
        "maxChannel": max_sample["channel"],
        "ave": ave_val,
        "std": std_val,
    }


def _find_matching_request_item(definition, item_by_header):
    if not item_by_header:
        return {}
    candidates = [definition["dataCode"], definition["dataName"], *definition["aliases"]]
    for candidate in candidates:
        key = _norm_text(candidate)
        if key in item_by_header:
            return item_by_header[key]
        underscored = key.replace(" ", "_")
        if underscored in item_by_header:
            return item_by_header[underscored]
    return {}


def parse_chipping_workbook(
    workbook,
    *,
    request_items=None,
    expected_template_profile=None,
    submission_id=None,
):
    """Parse a fixed Chipping Excel workbook (Standard or Extended Backside Length)."""
    worksheet, header_row = detect_chipping_worksheet(workbook)
    if worksheet is None:
        return None

    item_by_header = {}
    for row in request_items or []:
        for key in (row.get("data_code"), row.get("data_name")):
            if key:
                norm = _norm_text(key)
                item_by_header[norm] = row
                item_by_header[norm.replace(" ", "_")] = row

    column_map, no_columns = _extract_primary_columns(worksheet, header_row)
    primary_no_col = no_columns[0] if no_columns else 1

    has_backside_length = any(
        metric == "BACK_SIDE_CHIPPING_LENGTH" for metric, _ in column_map
    )
    detected_profile = (
        "CHIPPING_BACKSIDE_LENGTH" if has_backside_length else "CHIPPING_STANDARD"
    )

    warnings = []
    expected_code = str(expected_template_profile or "").strip().upper() or None
    if expected_code and expected_code != detected_profile:
        expected_label = (
            FIXED_TEMPLATE_PROFILES.get(expected_code, {}).get("label") or expected_code
        )
        detected_label = (
            FIXED_TEMPLATE_PROFILES.get(detected_profile, {}).get("label") or detected_profile
        )
        warnings.append(
            f"Template mismatch: Request specifies '{expected_label}', "
            f"but uploaded file matches '{detected_label}'."
        )

    data_start_row = header_row + 3
    samples_by_metric = {defn["key"]: [] for defn in _METRIC_DEFINITIONS}
    last_data_row = data_start_row - 1
    max_data_scan_row = min(worksheet.max_row or 0, data_start_row + 500)
    pre_data_misses = 0

    for r in range(data_start_row, max_data_scan_row + 1):
        sample_no = _to_int_sample_no(
            worksheet.cell(row=r, column=primary_no_col).value
        )
        if sample_no is None:
            if last_data_row >= data_start_row:
                break
            pre_data_misses += 1
            if pre_data_misses >= 10:
                break
            continue
        last_data_row = r
        for defn in _METRIC_DEFINITIONS:
            key = defn["key"]
            for channel in ("CH1", "CH2"):
                col = column_map.get((key, channel))
                if col is None:
                    continue
                val = _to_float(worksheet.cell(row=r, column=col).value)
                if val is not None:
                    samples_by_metric[key].append(
                        {"sampleNo": sample_no, "channel": channel, "value": val}
                    )

    form_metadata = _extract_form_metadata(
        worksheet,
        max(last_data_row + 1, data_start_row),
    )
    photos = _extract_photo_images(workbook, submission_id=submission_id)

    metric_summaries = []
    analysis_columns = []
    overall_verdicts = []

    for defn in _METRIC_DEFINITIONS:
        key = defn["key"]
        samples = samples_by_metric[key]
        if not samples:
            continue

        req_item = _find_matching_request_item(defn, item_by_header)
        lsl = _to_float(req_item.get("lsl"))
        usl = _to_float(req_item.get("usl"))
        target_raw = req_item.get("target")
        target_num = _to_float(target_raw)
        target = (
            target_num
            if target_num is not None
            else (str(target_raw).strip() if target_raw not in (None, "") else None)
        )
        spec_source = "REQUEST_SPEC" if (lsl is not None or usl is not None) else "NONE"
        if spec_source == "NONE" and defn["formSpecKey"]:
            form_limit = (form_metadata.get(defn["formSpecKey"]) or {}).get("limit")
            if form_limit is not None:
                usl = float(form_limit)
                spec_source = "FORM_SPEC"

        samples_ordered = sorted(
            samples,
            key=lambda s: (0 if s["channel"] == "CH1" else 1, s["sampleNo"]),
        )
        ch1_samples = [s for s in samples_ordered if s["channel"] == "CH1"]
        ch2_samples = [s for s in samples_ordered if s["channel"] == "CH2"]

        overall_stats = _compute_stats(samples_ordered)
        ch1_stats = _compute_stats(ch1_samples)
        ch2_stats = _compute_stats(ch2_samples)

        out_of_spec = sum(
            (lsl is not None and s["value"] < lsl)
            or (usl is not None and s["value"] > usl)
            for s in samples_ordered
        )
        if lsl is None and usl is None:
            verdict = "NO_SPEC"
        elif out_of_spec > 0:
            verdict = "FAIL"
        else:
            verdict = "PASS"
        if verdict != "NO_SPEC":
            overall_verdicts.append(verdict)

        ppk = None
        if overall_stats["std"] is not None and overall_stats["std"] > 0:
            ave = overall_stats["ave"]
            std = overall_stats["std"]
            candidates = []
            if usl is not None:
                candidates.append((usl - ave) / (3.0 * std))
            if lsl is not None:
                candidates.append((ave - lsl) / (3.0 * std))
            if candidates:
                ppk = min(candidates)

        metric_summaries.append({
            "key": key,
            "dataCode": req_item.get("data_code") or defn["dataCode"],
            "dataName": req_item.get("data_name") or defn["dataName"],
            "unit": req_item.get("standard_unit") or defn["unit"],
            "lsl": lsl,
            "target": target,
            "usl": usl,
            "specSource": spec_source,
            "outOfSpec": out_of_spec,
            "verdict": verdict,
            "ppk": ppk,
            "overall": overall_stats,
            "ch1": ch1_stats,
            "ch2": ch2_stats,
        })

        analysis_columns.append({
            "header": defn["dataCode"],
            "dataCode": req_item.get("data_code") or defn["dataCode"],
            "dataName": req_item.get("data_name") or defn["dataName"],
            "unit": req_item.get("standard_unit") or defn["unit"],
            "lsl": lsl,
            "target": target,
            "usl": usl,
            "values": [s["value"] for s in samples_ordered],
            "xValues": [s["channel"] for s in samples_ordered],
            "xHierarchyValues": [[s["channel"], s["sampleNo"]] for s in samples_ordered],
            "xAxes": [
                {"column": "CHANNEL", "level": 1},
                {"column": "SAMPLE_NO", "level": 2},
            ],
            "role": "Y_AXIS",
            "groupBy": "CHANNEL",
            "trendOrder": len(analysis_columns) + 1,
            "outOfSpec": out_of_spec,
        })

    def _highlight_for(metric_key):
        entry = next((m for m in metric_summaries if m["key"] == metric_key), None)
        if not entry:
            return None
        return {
            "key": entry["key"],
            "dataName": entry["dataName"],
            "unit": entry["unit"],
            "max": entry["overall"]["max"],
            "maxChannel": entry["overall"]["maxChannel"],
            "maxSampleNo": entry["overall"]["maxSampleNo"],
            "ch1Max": entry["ch1"]["max"],
            "ch1MaxSampleNo": entry["ch1"]["maxSampleNo"],
            "ch2Max": entry["ch2"]["max"],
            "ch2MaxSampleNo": entry["ch2"]["maxSampleNo"],
            "lsl": entry["lsl"],
            "usl": entry["usl"],
            "specSource": entry["specSource"],
            "outOfSpec": entry["outOfSpec"],
            "verdict": entry["verdict"],
        }

    overall_verdict = (
        "FAIL"
        if "FAIL" in overall_verdicts
        else ("PASS" if overall_verdicts else "NO_SPEC")
    )

    return {
        "sheets": [
            {
                "name": worksheet.title,
                "columns": analysis_columns,
            }
        ],
        "warnings": warnings,
        "chippingSummary": {
            "sheetName": worksheet.title,
            "detectedProfile": detected_profile,
            "detectedProfileLabel": FIXED_TEMPLATE_PROFILES[detected_profile]["label"],
            "expectedProfile": expected_code,
            "expectedProfileLabel": (
                FIXED_TEMPLATE_PROFILES.get(expected_code, {}).get("label")
                if expected_code
                else None
            ),
            "overallVerdict": overall_verdict,
            "highlights": {
                "topSide": _highlight_for("TOP_SIDE_CHIPPING"),
                "backSide": _highlight_for("BACK_SIDE_CHIPPING"),
                "backSideLength": _highlight_for("BACK_SIDE_CHIPPING_LENGTH"),
                "wallSide": _highlight_for("WALL_SIDE_CHIPPING"),
            },
            "metrics": metric_summaries,
            "formMetadata": form_metadata,
            "photos": photos,
        },
    }
