"""Excel template hidden flag stamping and auto-identification engine."""

from io import BytesIO
from pathlib import Path
import re
from urllib.parse import quote, unquote
import xml.etree.ElementTree as ET
import zipfile

from src.chipping_form_parser import (
    detect_chipping_worksheet,
    get_fixed_template_profile,
)
from src.excel_safety import safe_load_workbook, validate_ooxml_archive
from src.process_group_engine import resolve_group_for_process
from src.process_template_engine import (
    get_or_compute_template_inspection,
    list_process_templates_for,
)
from src.template_inspector import inspect_excel_template

STAMP_PREFIX = "NPI_TPL:v1:"
_STAMP_TOKEN_RE = re.compile(r"NPI_TPL:v1:[^\s,;]*(?:;[^\s,;]+)*")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_SYNTHETIC_COL_RE = re.compile(r"^column[a-z]{1,3}$")

_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_DCTERMS_NS = "http://purl.org/dc/terms/"
_DCMITYPE_NS = "http://purl.org/dc/dcmitype/"
_XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

ET.register_namespace("cp", _CP_NS)
ET.register_namespace("dc", _DC_NS)
ET.register_namespace("dcterms", _DCTERMS_NS)
ET.register_namespace("dcmitype", _DCMITYPE_NS)
ET.register_namespace("xsi", _XSI_NS)


def _encode_stamp_value(value):
    return quote(str(value or "").strip(), safe="")


def _build_stamp_token(template_id, product_code="", process_code="", request_id=""):
    return (
        f"{STAMP_PREFIX}"
        f"id={_encode_stamp_value(template_id)};"
        f"prod={_encode_stamp_value(product_code)};"
        f"proc={_encode_stamp_value(process_code)};"
        f"req={_encode_stamp_value(request_id)}"
    )


def _parse_stamp_token(keywords_text):
    if not keywords_text:
        return None
    match = _STAMP_TOKEN_RE.search(str(keywords_text))
    if not match:
        return None
    body = match.group(0)[len(STAMP_PREFIX):]
    parsed = {}
    for part in body.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        parsed[k] = unquote(v)
    tid = str(parsed.get("id") or "").strip()
    if not tid:
        return None
    return {
        "templateId": tid,
        "productCode": str(parsed.get("prod") or "").strip(),
        "processCode": str(parsed.get("proc") or "").strip(),
        "requestId": str(parsed.get("req") or "").strip(),
    }


def _strip_existing_stamp(keywords_text):
    if not keywords_text:
        return ""
    cleaned = _STAMP_TOKEN_RE.sub("", str(keywords_text))
    return re.sub(r"\s{2,}", " ", cleaned).strip(" ,;")


def stamp_template_bytes(
    file_bytes,
    template_id,
    product_code="",
    process_code="",
    request_id="",
):
    """Embed a hidden template flag token into docProps/core.xml keywords."""
    raw = bytes(file_bytes or b"")
    clean_tid = str(template_id or "").strip()
    if not raw or not clean_tid:
        return raw

    validate_ooxml_archive(raw, allow_macros=True)

    token = _build_stamp_token(
        clean_tid,
        product_code=product_code,
        process_code=process_code,
        request_id=request_id,
    )

    in_buf = BytesIO(raw)
    out_buf = BytesIO()
    with zipfile.ZipFile(in_buf, "r") as zin:
        names = zin.namelist()
        core_member = next(
            (name for name in names if name.lstrip("/").lower() == "docprops/core.xml"),
            None,
        )
        if core_member is None:
            return raw

        core_xml_bytes = zin.read(core_member)
        # Safe: validate_ooxml_archive above already rejected DTD/ENTITY and oversized XML.
        root = ET.fromstring(core_xml_bytes)  # nosec B314
        keywords_tag = f"{{{_CP_NS}}}keywords"
        keywords_el = root.find(keywords_tag)
        if keywords_el is None:
            keywords_el = ET.SubElement(root, keywords_tag)
        existing_clean = _strip_existing_stamp(keywords_el.text or "")
        keywords_el.text = f"{existing_clean} {token}".strip() if existing_clean else token
        updated_core_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)

        with zipfile.ZipFile(out_buf, "w") as zout:
            for info in zin.infolist():
                data = updated_core_bytes if info.filename == core_member else zin.read(info.filename)
                cloned = zipfile.ZipInfo(
                    filename=info.filename,
                    date_time=(
                        info.date_time
                        if info.date_time >= (1980, 1, 1, 0, 0, 0)
                        else (1980, 1, 1, 0, 0, 0)
                    ),
                )
                cloned.compress_type = info.compress_type
                cloned.external_attr = info.external_attr
                cloned.create_system = info.create_system
                zout.writestr(cloned, data)

    return out_buf.getvalue()


def extract_template_stamp(source):
    """Extract embedded template stamp from an Excel file bytes, stream, or path."""
    if source is None:
        return None
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        if not raw:
            return None
        stream = BytesIO(raw)
    elif isinstance(source, Path):
        if not source.is_file():
            return None
        stream = BytesIO(source.read_bytes())
    else:
        pos = source.tell()
        source.seek(0)
        raw = source.read()
        source.seek(pos)
        if not raw:
            return None
        stream = BytesIO(raw)

    try:
        validate_ooxml_archive(stream, allow_macros=True)
    except ValueError:
        return None

    stream.seek(0)
    try:
        with zipfile.ZipFile(stream, "r") as zin:
            core_member = next(
                (name for name in zin.namelist() if name.lstrip("/").lower() == "docprops/core.xml"),
                None,
            )
            if core_member is None:
                return None
            # Safe: validate_ooxml_archive above already rejected DTD/ENTITY and oversized XML.
            root = ET.fromstring(zin.read(core_member))  # nosec B314
    except (zipfile.BadZipFile, ET.ParseError, OSError, ValueError):
        return None

    keywords_el = root.find(f"{{{_CP_NS}}}keywords")
    if keywords_el is None or not keywords_el.text:
        return None
    return _parse_stamp_token(keywords_el.text)


def _norm_token(value):
    return _NON_ALNUM_RE.sub("", str(value or "").strip().lower())


def _extract_inspection_features(inspection):
    sheet_names = set()
    column_labels = set()
    metadata_keys = set()
    for sheet in (inspection or {}).get("sheets") or []:
        if sheet.get("sheetType") == "image_sheet":
            continue
        sname = _norm_token(sheet.get("sheetName"))
        if sname:
            sheet_names.add(sname)
        for m in sheet.get("metadata") or []:
            mkey = _norm_token(m.get("key"))
            if mkey:
                metadata_keys.add(mkey)
        for tbl in list(sheet.get("tables") or []) + list(sheet.get("formulaTables") or []):
            for col in tbl.get("columns") or []:
                clabel = _norm_token(col.get("label"))
                if clabel and not _SYNTHETIC_COL_RE.fullmatch(clabel):
                    column_labels.add(clabel)
    return sheet_names, column_labels, metadata_keys


def _jaccard(set_a, set_b):
    if not set_a or not set_b:
        return 0.0
    union = set_a | set_b
    return len(set_a & set_b) / len(union) if union else 0.0


def _filename_similarity(uploaded_name, candidate_name, candidate_file_name):
    up_stem = _norm_token(Path(str(uploaded_name or "")).stem)
    if not up_stem:
        return 0.0
    best = 0.0
    for target in (candidate_name, Path(str(candidate_file_name or "")).stem):
        t_norm = _norm_token(target)
        if not t_norm:
            continue
        if t_norm == up_stem:
            return 1.0
        if t_norm in up_stem or up_stem in t_norm:
            best = max(best, 0.75)
    return best


def _build_candidates(product_code, process_code, selected_template_ids=None):
    candidates = []
    seen_ids = set()
    uploaded_entries = []

    if product_code and process_code:
        try:
            uploaded_entries = list_process_templates_for(product_code, process_code)
        except ValueError:
            uploaded_entries = []
        for entry in uploaded_entries:
            tid = str(entry.get("templateId") or "").strip()
            if not tid or tid in seen_ids:
                continue
            inspection = entry.get("inspection")
            if not isinstance(inspection, dict) or inspection.get("sheets") is None:
                try:
                    computed = get_or_compute_template_inspection(product_code, process_code, tid)
                    if computed is not None:
                        inspection = computed.get("inspection")
                except Exception:
                    inspection = None
            seen_ids.add(tid)
            candidates.append({
                "id": tid,
                "name": str(entry.get("templateName") or entry.get("fileName") or tid),
                "fileName": str(entry.get("fileName") or ""),
                "kind": "uploaded",
                "inspection": inspection,
            })

    selected_upper = {
        str(raw_id or "").strip().upper()
        for raw_id in (selected_template_ids or [])
        if str(raw_id or "").strip()
    }
    group_profiles = list((resolve_group_for_process(process_code).get("rules") or {}).get("templateProfiles") or [])
    allowed_profiles = []
    for raw_id in selected_upper:
        if get_fixed_template_profile(raw_id) is not None and raw_id not in allowed_profiles:
            allowed_profiles.append(raw_id)
    if not uploaded_entries:
        for prof_code in group_profiles:
            upper_code = str(prof_code or "").strip().upper()
            if upper_code and upper_code not in allowed_profiles:
                allowed_profiles.append(upper_code)

    for prof_code in allowed_profiles:
        profile = get_fixed_template_profile(prof_code)
        if profile is None:
            continue
        code = profile["code"]
        if code in seen_ids:
            continue
        inspection = None
        asset_path = profile.get("assetPath")
        if asset_path is not None and Path(asset_path).is_file():
            try:
                inspection = inspect_excel_template(Path(asset_path))
            except Exception:
                inspection = None
        seen_ids.add(code)
        candidates.append({
            "id": code,
            "name": profile["label"],
            "fileName": profile["fileName"],
            "kind": "fixed",
            "inspection": inspection,
            "expectedBacksideMetrics": list(profile.get("expectedBacksideMetrics") or []),
        })

    return candidates


def _match_result(matched, template_id="", template_name="", kind="", method="unmatched", confidence=0.0):
    return {
        "matched": bool(matched),
        "templateId": str(template_id or ""),
        "templateName": str(template_name or ""),
        "kind": str(kind or ""),
        "method": str(method or "unmatched"),
        "confidence": round(float(confidence or 0.0), 2),
    }


def identify_submission_template(
    file_bytes,
    file_name,
    product_code,
    process_code,
    selected_template_ids=None,
):
    """Identify which process template an uploaded Excel workbook corresponds to."""
    candidates = _build_candidates(product_code, process_code, selected_template_ids=selected_template_ids)
    if not candidates:
        return _match_result(False, method="unmatched", confidence=0.0)

    selected_norm = {str(item or "").strip() for item in (selected_template_ids or []) if str(item or "").strip()}
    selected_upper = {item.upper() for item in selected_norm}

    # Pass 1: Hidden flag stamp in OOXML core properties.
    stamp = extract_template_stamp(file_bytes)
    if stamp and stamp.get("templateId"):
        stamped_id = stamp["templateId"]
        for cand in candidates:
            if cand["id"] == stamped_id or (cand["kind"] == "fixed" and cand["id"].upper() == stamped_id.upper()):
                return _match_result(
                    True,
                    template_id=cand["id"],
                    template_name=cand["name"],
                    kind=cand["kind"],
                    method="stamp",
                    confidence=1.0,
                )

    # Pass 2: Structural & header inspection similarity.
    is_xlsm = Path(str(file_name or "")).suffix.lower() == ".xlsm"
    try:
        sub_inspection = inspect_excel_template(BytesIO(file_bytes), allow_macros=is_xlsm)
    except Exception:
        sub_inspection = None

    if sub_inspection is None:
        return _match_result(False, method="unmatched", confidence=0.0)

    has_fixed_candidates = any(cand["kind"] == "fixed" for cand in candidates)
    chipping_detected = False
    if has_fixed_candidates:
        try:
            wb = safe_load_workbook(
                BytesIO(file_bytes),
                data_only=True,
                read_only=False,
                allow_macros=is_xlsm,
            )
            try:
                chipping_ws, _ = detect_chipping_worksheet(wb)
                chipping_detected = chipping_ws is not None
            finally:
                wb.close()
        except Exception:
            chipping_detected = False

    sub_sheets, sub_cols, sub_meta = _extract_inspection_features(sub_inspection)

    cand_features = []
    col_counts = {}
    for cand in candidates:
        cand_sheets, cand_cols, cand_meta = _extract_inspection_features(cand.get("inspection"))
        cand_features.append((cand, cand_sheets, cand_cols, cand_meta))
        for col in cand_cols:
            col_counts[col] = col_counts.get(col, 0) + 1

    discrim_cols = (
        {col for col, cnt in col_counts.items() if 0 < cnt < len(cand_features)}
        if len(cand_features) > 1
        else set()
    )
    sub_discrim = sub_cols & discrim_cols if discrim_cols else set()

    scored = []
    for cand, cand_sheets, cand_cols, cand_meta in cand_features:
        col_sim = _jaccard(sub_cols, cand_cols)
        meta_sim = _jaccard(sub_meta, cand_meta)
        sheet_sim = _jaccard(sub_sheets, cand_sheets)
        file_sim = _filename_similarity(file_name, cand["name"], cand["fileName"])
        if not cand_cols and not sub_cols and cand_meta:
            score = 0.65 * meta_sim + 0.25 * sheet_sim + 0.10 * file_sim
        else:
            score = (
                0.60 * col_sim
                + 0.20 * meta_sim
                + 0.12 * sheet_sim
                + 0.08 * file_sim
            )
        if discrim_cols and col_sim >= 0.30:
            cand_discrim = cand_cols & discrim_cols
            if sub_discrim == cand_discrim:
                score = min(0.99, score + 0.10)
            else:
                sym_diff = sub_discrim ^ cand_discrim
                score = max(0.0, score - 0.08 * (len(sym_diff) / len(discrim_cols)))
        if cand["kind"] == "fixed" and chipping_detected:
            score = max(score, 0.72)
        is_selected = cand["id"] in selected_norm or cand["id"].upper() in selected_upper
        if is_selected and score > 0.0:
            score = min(0.99, score + 0.03)
        scored.append((score, cand))

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_cand = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    is_clear_winner = (
        best_score >= 0.45
        and (
            len(scored) == 1
            or (best_score - second_score) >= 0.08
            or best_score >= 0.80
        )
    )
    if is_clear_winner:
        return _match_result(
            True,
            template_id=best_cand["id"],
            template_name=best_cand["name"],
            kind=best_cand["kind"],
            method="structure",
            confidence=best_score,
        )

    return _match_result(False, method="unmatched", confidence=best_score)
