import sqlite3
from io import BytesIO
from pathlib import Path, PureWindowsPath

from flask import (
    Blueprint,
    current_app,
    jsonify,
    request,
    send_file,
)
from flask_login import (
    current_user,
)

from app.decorators import require_role
from app.security import resolve_path_within, sanitize_download_name
from src.database import DATABASE_PATH, Database, get_application_root
from src.activity import (
    notify_request_participants,
    operator_assigned_to_group,
    operator_assigned_to_request,
    operator_can_access_request_files,
    record_audit,
    utc_now_text,
)
from src.excel_safety import safe_load_workbook
from src.submission_engine import (
    ALLOWED_SUBMISSION_EXTENSIONS,
    INLINE_PREVIEW_MIME_TYPES,
    SubmissionEngine,
    is_excel_submission_extension,
    legacy_submission_tail,
    validate_submission_file,
)
from src.chipping_form_parser import (
    detect_chipping_worksheet,
    parse_chipping_workbook,
)
from src.process_template_engine import (
    CONFIG_SHEET_NAME,
    get_or_compute_template_inspection,
    is_image_sheet,
)
from src.request_metadata_store import (
    add_submission_comment,
    extract_commented_removed_submissions,
    load_request_metadata,
    update_group_operator_note,
    update_request_active_submissions,
    update_request_operator_note,
    update_submission_template_matches,
)
from src.template_inspector import extract_auto_analysis_sheets
from src.template_matcher import identify_submission_template


def _db_path_or_none():
    return getattr(database, "database_path", None)


def _active_submissions_for_request(connection, request_id, role="OPERATOR"):
    """Resolve active submission rows for a request (supports multi-file activeSubmissionIds)."""
    db_path = _db_path_or_none()
    meta = load_request_metadata(request_id, database_path=db_path) if db_path else {}
    active_ids = meta.get("activeSubmissionIds")
    try:
        all_rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT submission_id, request_id, version, original_name,
                       stored_path, uploaded_by, uploaded_at, submitted_at, status
                FROM submissions
                WHERE request_id = ? AND status != 'REMOVED'
                ORDER BY version DESC
                """,
                (request_id,),
            ).fetchall()
        ]
    except Exception:
        return []
    if not all_rows:
        return []
    if active_ids is not None:
        id_set = set(active_ids)
        filtered = [row for row in all_rows if row["submission_id"] in id_set]
        if filtered:
            all_rows = filtered
        elif not active_ids:
            all_rows = []
        else:
            all_rows = all_rows[:1]
    else:
        all_rows = all_rows[:1]
    if role == "OWNER":
        all_rows = [row for row in all_rows if row["status"] == "SUBMITTED"]
    matches = meta.get("submissionTemplates") or {}
    comments_map = meta.get("submissionComments") or {}
    for row in all_rows:
        match_info = matches.get(row["submission_id"])
        row["matched_template"] = dict(match_info) if isinstance(match_info, dict) else None
        row["comments"] = list(comments_map.get(row["submission_id"]) or [])
    return all_rows


def load_previous_commented_submissions(connection, request_id, submission_comments=None):
    """Fetch previously submitted (now removed/replaced) files that still carry Owner comments."""
    comments_map = submission_comments if isinstance(submission_comments, dict) else {}
    if not comments_map:
        return []
    try:
        rows = connection.execute(
            """
            SELECT submission_id, status, version, original_name,
                   uploaded_by, uploaded_at, submitted_at
            FROM submissions
            WHERE request_id = ? AND status = 'REMOVED' AND submitted_at IS NOT NULL
            ORDER BY version DESC
            """,
            (request_id,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return extract_commented_removed_submissions(rows, submission_comments=comments_map)


PROJECT_ROOT = get_application_root()

STORAGE_PATH = (
    PROJECT_ROOT
    / "storage"
    / "submissions"
)


STORAGE_PATH.mkdir(
    parents=True,
    exist_ok=True,
)


database = Database(
    DATABASE_PATH
)

submission_engine = (
    SubmissionEngine(
        database,
        STORAGE_PATH,
    )
)


submission_blueprint = Blueprint(
    "submissions",
    __name__,
)


def get_authorized_submission_request(submission, *, allow_commented_removed=False):
    role = getattr(current_user, "approved_role", None)
    if role not in ("ADMIN", "OWNER", "OPERATOR"):
        return None, (jsonify({
            "status": "FORBIDDEN",
            "message": "Permission denied.",
        }), 403)

    is_commented_removed = False
    if submission.get("status") == "REMOVED":
        if not allow_commented_removed or not submission.get("submitted_at"):
            return None, (jsonify({
                "status": "NOT_FOUND",
                "message": "Submission was not found.",
            }), 404)
        db_path = _db_path_or_none()
        meta = load_request_metadata(submission["request_id"], database_path=db_path) if db_path else {}
        thread = (meta.get("submissionComments") or {}).get(submission.get("submission_id"))
        if not isinstance(thread, list) or not thread:
            return None, (jsonify({
                "status": "NOT_FOUND",
                "message": "Submission was not found.",
            }), 404)
        is_commented_removed = True

    if (
        role == "OWNER"
        and not is_commented_removed
        and submission.get("status") != "SUBMITTED"
    ):
        return None, (jsonify({
            "status": "FORBIDDEN",
            "message": (
                "The Operator must submit this workbook before the Owner "
                "can view it."
            ),
        }), 403)

    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (submission["request_id"],),
        ).fetchone()
        owner_authorized = (
            not is_commented_removed
            or (
                request_row is not None
                and request_row["created_by_user_id"] is not None
                and str(request_row["created_by_user_id"]) == str(current_user.user_id)
            )
        )
        authorized = (
            request_row is not None
            and (
                role == "ADMIN"
                or (role == "OWNER" and owner_authorized)
                or (
                    role == "OPERATOR"
                    and (
                        operator_assigned_to_request(
                            connection,
                            dict(request_row),
                            current_user.user_id,
                        )
                        if is_commented_removed
                        else operator_can_access_request_files(
                            connection,
                            dict(request_row),
                            current_user.user_id,
                        )
                    )
                )
            )
        )

    if request_row is None:
        return None, (jsonify({
            "status": "NOT_FOUND",
            "message": "The related request was not found.",
        }), 404)

    if not authorized:
        return None, (jsonify({
            "status": "FORBIDDEN",
            "message": "This submission is not assigned to your account.",
        }), 403)

    return request_row, None


@submission_blueprint.get("/api/submissions/<string:submission_id>/analysis")
@require_role("OWNER", "OPERATOR", "ADMIN")
def analyze_submission(submission_id):
    submission = submission_engine.get(submission_id)
    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    request_row, access_error = get_authorized_submission_request(submission)
    if access_error:
        return access_error
    with database.connect() as connection:
        item_rows = connection.execute(
            """
            SELECT data_code, data_name, lsl, target, usl,
                   expected_value, standard_unit
            FROM request_items
            WHERE request_id = ?
            ORDER BY id
            """,
            (submission["request_id"],),
        ).fetchall()
    item_by_header = {}
    for row in item_rows:
        item = dict(row)
        for key in (item["data_code"], item["data_name"]):
            if key:
                item_by_header[str(key).strip().upper()] = item
    stored_file = resolve_submission_file(submission)
    if stored_file is None or not stored_file.is_file():
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": "The submission file was not found on the server.",
        }), 404
    if not is_excel_submission_extension(stored_file.suffix):
        return jsonify({
            "status": "ANALYSIS_UNSUPPORTED",
            "message": "Data analysis is only supported for Excel (.xlsx, .xlsm) files.",
        }), 400
    try:
        workbook = safe_load_workbook(
            stored_file,
            data_only=True,
            read_only=True,
        )
    except Exception:
        current_app.logger.exception(
            "Unable to open submission %s for analysis.",
            submission_id,
        )
        return jsonify({
            "status": "ANALYSIS_FAILED",
            "message": "Unable to read the submitted Excel workbook.",
        }), 422
    sheets = []
    warnings = []
    chipping_summary = None
    try:
        has_explicit_config = (
            CONFIG_SHEET_NAME in workbook.sheetnames
            or "_TemplateConfig" in workbook.sheetnames
        )
        chipping_sheet, _ = (
            (None, None)
            if has_explicit_config
            else detect_chipping_worksheet(workbook)
        )
        if chipping_sheet is not None:
            # Fixed chipping parsing needs merged_cells and _images, unavailable in read_only=True.
            workbook.close()
            workbook = safe_load_workbook(
                stored_file,
                data_only=True,
                read_only=False,
            )
            req_meta = (
                load_request_metadata(
                    submission["request_id"],
                    database_path=database.database_path,
                )
                if submission.get("request_id")
                else {"templateProfile": ""}
            )
            expected_profile = req_meta.get("templateProfile") or None
            parsed = parse_chipping_workbook(
                workbook,
                request_items=[dict(row) for row in item_rows],
                expected_template_profile=expected_profile,
                submission_id=submission_id,
            )
            if parsed is not None:
                sheets = parsed["sheets"]
                warnings = parsed["warnings"]
                chipping_summary = parsed["chippingSummary"]
        skip_flat_fallback = False
        if chipping_summary is None and not has_explicit_config:
            saved_inspection = None
            try:
                req_meta = (
                    load_request_metadata(
                        submission["request_id"],
                        database_path=database.database_path,
                    )
                    if submission.get("request_id")
                    else {}
                )
                matched = (req_meta.get("submissionTemplates") or {}).get(submission_id)
                if (
                    isinstance(matched, dict)
                    and matched.get("matched")
                    and matched.get("kind") != "fixed"
                    and matched.get("templateId")
                ):
                    tpl_meta = get_or_compute_template_inspection(
                        request_row["product_code"],
                        request_row["process_code"],
                        template_id=matched["templateId"],
                    )
                    if isinstance(tpl_meta, dict) and isinstance(tpl_meta.get("inspection"), dict):
                        saved_inspection = tpl_meta["inspection"]
            except Exception:
                saved_inspection = None
            try:
                sheets = extract_auto_analysis_sheets(
                    stored_file,
                    item_by_header=item_by_header,
                    saved_inspection=saved_inspection,
                    allow_macros=(stored_file.suffix.lower() == ".xlsm"),
                )
                if (
                    not sheets
                    and isinstance(saved_inspection, dict)
                    and any(
                        (s.get("tables") or s.get("formulaTables"))
                        for s in (saved_inspection.get("sheets") or [])
                    )
                ):
                    skip_flat_fallback = True
            except Exception:
                current_app.logger.exception(
                    "Auto table inspection failed for submission %s; falling back to flat reader.",
                    submission_id,
                )
                sheets = []
        if chipping_summary is None and not sheets and not skip_flat_fallback:
            template_config = {}
            config_sheet_name = CONFIG_SHEET_NAME
            if config_sheet_name not in workbook.sheetnames:
                config_sheet_name = "_TemplateConfig"
            if config_sheet_name in workbook.sheetnames:
                config_rows = workbook[config_sheet_name].iter_rows(
                    values_only=True
                )
                config_headers = list(next(config_rows, ()))
                for row in config_rows:
                    config = dict(zip(config_headers, row))
                    sheet_name = str(config.get("SheetName") or "")
                    column_name = str(config.get("ColumnName") or "").upper()
                    if sheet_name and column_name:
                        if "Axis" in config:
                            axis = str(
                                config.get("Axis") or "Y"
                            ).upper()
                            config["Role"] = {
                                "X": "X_AXIS",
                                "IGNORE": "IGNORE",
                            }.get(axis, "Y_AXIS")
                        template_config[(sheet_name, column_name)] = config
            if config_sheet_name == CONFIG_SHEET_NAME:
                configured_levels = {}
                valid_axes = {"X", "Y", "IGNORE"}
                for key, config in template_config.items():
                    axis = str(config.get("Axis") or "").upper()
                    if axis not in valid_axes:
                        warnings.append(
                            f"{key[0]}.{key[1]} has invalid Axis '{axis}'."
                        )
                    if axis == "X":
                        level = config.get("Level")
                        try:
                            level = int(level)
                        except (TypeError, ValueError):
                            level = None
                        if level is None or level < 1:
                            warnings.append(
                                f"{key[0]}.{key[1]} must have a positive X Level."
                            )
                        else:
                            configured_levels.setdefault(key[0], []).append(level)
                for sheet_name, levels in configured_levels.items():
                    duplicates = sorted({
                        level for level in levels if levels.count(level) > 1
                    })
                    if duplicates:
                        warnings.append(
                            f"{sheet_name} has duplicate X levels: "
                            + ", ".join(str(level) for level in duplicates)
                            + "."
                        )
            for worksheet in workbook.worksheets:
                if worksheet.title.startswith("_") or is_image_sheet(worksheet.title):
                    continue
                rows = list(worksheet.iter_rows(values_only=True))
                if not rows:
                    continue
                headers = [
                    str(value).strip() if value is not None else ""
                    for value in rows[0]
                ]
                columns = []
                for column_index, header in enumerate(headers):
                    values = [
                        row[column_index]
                        for row in rows[1:]
                        if column_index < len(row)
                        and row[column_index] not in (None, "")
                    ]
                    if not values:
                        continue
                    config = template_config.get(
                        (worksheet.title, header.upper()),
                        {},
                    )
                    configured_role = config.get("Role") or "Y_AXIS"
                    if configured_role in {"X_AXIS", "IGNORE"}:
                        continue
                    item = item_by_header.get(header.upper(), {})
                    numeric_values = []
                    x_values = []
                    x_hierarchy_values = []
                    x_axis_columns = sorted(
                        (
                            (
                                str(
                                    template_config.get(
                                        (
                                            worksheet.title,
                                            configured_header.upper(),
                                        ),
                                        {},
                                    ).get("Level")
                                    or "999"
                                ).isdigit()
                                and int(
                                    template_config.get(
                                        (
                                            worksheet.title,
                                            configured_header.upper(),
                                        ),
                                        {},
                                    ).get("Level")
                                    or 999
                                )
                                or 999,
                                index,
                                configured_header,
                            )
                            for index, configured_header in enumerate(headers)
                            if template_config.get(
                                (worksheet.title, configured_header.upper()),
                                {},
                            ).get("Role") == "X_AXIS"
                        ),
                        key=lambda item: (item[0], item[1]),
                    )
                    for row in rows[1:]:
                        if column_index >= len(row) or row[column_index] in (None, ""):
                            continue
                        try:
                            numeric_values.append(float(row[column_index]))
                        except (TypeError, ValueError):
                            continue
                    x_axis_values = []
                    if x_axis_columns:
                        for row in rows[1:]:
                            if (
                                column_index >= len(row)
                                or row[column_index] in (None, "")
                            ):
                                continue
                            try:
                                float(row[column_index])
                            except (TypeError, ValueError):
                                continue
                            hierarchy_values = [
                                row[x_index]
                                if x_index < len(row)
                                else None
                                for _, x_index, _ in x_axis_columns
                            ]
                            x_values.append(
                                hierarchy_values[0]
                                if hierarchy_values
                                else None
                            )
                            x_hierarchy_values.append(hierarchy_values)
                            x_axis_values = [
                                {
                                    "column": x_header,
                                    "level": level,
                                }
                                for level, _, x_header in x_axis_columns
                            ]
                    lsl = item.get("lsl")
                    target = item.get("target")
                    usl = item.get("usl")
                    try:
                        lsl = float(lsl) if lsl not in (None, "") else None
                    except (TypeError, ValueError):
                        lsl = None
                    if isinstance(target, str):
                        target = target.strip()
                    if target in (None, ""):
                        target = None
                    else:
                        try:
                            target = float(target)
                        except (TypeError, ValueError):
                            target = str(target)
                    try:
                        usl = float(usl) if usl not in (None, "") else None
                    except (TypeError, ValueError):
                        usl = None
                    out_of_spec = sum(
                        (lsl is not None and value < lsl)
                        or (usl is not None and value > usl)
                        for value in numeric_values
                    )
                    columns.append({
                        "header": header or f"Column {column_index + 1}",
                        "dataCode": item.get("data_code"),
                        "dataName": item.get("data_name"),
                        "unit": item.get("standard_unit"),
                        "lsl": lsl,
                        "target": target,
                        "usl": usl,
                        "values": numeric_values,
                        "xValues": x_values,
                        "xHierarchyValues": x_hierarchy_values,
                        "xAxes": x_axis_values,
                        "role": config.get("Role") or "Y_AXIS",
                        "groupBy": config.get("GroupBy"),
                        "trendOrder": config.get("TrendOrder"),
                        "outOfSpec": out_of_spec,
                    })
                if columns:
                    sheets.append({
                        "name": worksheet.title,
                        "columns": columns,
                    })
    finally:
        workbook.close()
    return jsonify({
        "status": "COMPLETED",
        "submissionId": submission_id,
        "requestId": submission["request_id"],
        "submission": {
            "version": submission["version"],
            "fileName": submission["original_name"],
            "uploadedBy": submission["uploaded_by"],
            "uploadedAt": submission["uploaded_at"],
            "status": submission["status"],
        },
        "request": {
            "productCode": request_row["product_code"],
            "productName": request_row["product_name"],
            "processCode": request_row["process_code"],
            "processName": request_row["process_name"],
        },
        "sheets": sheets,
        "warnings": warnings,
        "chippingSummary": chipping_summary,
    })

@submission_blueprint.post(
    "/api/requests/"
    "<string:request_id>/upload"
)
@require_role(
    "OPERATOR",
    "ADMIN",
)
def upload_submission(request_id):
    is_operator = current_user.approved_role == "OPERATOR"
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        authorized = (
            request_row is not None
            and (
                not is_operator
                or operator_can_access_request_files(
                    connection,
                    dict(request_row),
                    current_user.user_id,
                )
            )
        )
        can_replace = authorized and (
            not is_operator
            or operator_assigned_to_request(connection, dict(request_row), current_user.user_id)
        )

    if request_row is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404

    if current_user.approved_role == "OPERATOR":
        if not authorized:
            return jsonify({
                "status": "FORBIDDEN",
                "message": "Only Operators assigned to this Request can upload files.",
            }), 403

    is_post_submit = request_row["status"] == "PENDING_REVIEW"
    if request_row["status"] not in ("PENDING_REQUEST", "REJECTED", "PENDING_REVIEW"):
        return jsonify({
            "status": "UPLOAD_NOT_ALLOWED",
            "message": "Files can no longer be uploaded after approval or cancellation.",
        }), 409
    if is_post_submit and not can_replace:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Only Operators assigned to this process can edit submitted files.",
        }), 403

    uploaded_files = [
        f for f in (request.files.getlist("files") or request.files.getlist("file"))
        if f is not None and (f.filename or "").strip()
    ]
    if not uploaded_files:
        raw_single = request.files.get("file") or (
            request.files.getlist("files")[0] if request.files.getlist("files") else None
        )
        if raw_single is not None and not (raw_single.filename or "").strip():
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "The uploaded file does not have a valid filename.",
            }), 400
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A file is required.",
        }), 400

    maximum_file_size = 50 * 1024 * 1024
    prepared_uploads = []
    for uploaded_file in uploaded_files:
        original_file_name = (uploaded_file.filename or "").strip()
        if not original_file_name:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "The uploaded file does not have a valid filename.",
            }), 400
        file_extension = Path(original_file_name).suffix.lower()
        if file_extension not in ALLOWED_SUBMISSION_EXTENSIONS:
            return jsonify({
                "status": "INVALID_FILE_TYPE",
                "message": (
                    "Unsupported file type. Allowed formats: .xlsx, .xlsm, .xls, "
                    ".csv, .txt, .pdf, .png, .jpg, .jpeg, .gif, .webp, .bmp, "
                    ".doc, .docx, .ppt, .pptx."
                ),
            }), 400
        file_bytes = uploaded_file.read()
        if not file_bytes:
            return jsonify({
                "status": "EMPTY_FILE",
                "message": "The uploaded file is empty.",
            }), 400
        if len(file_bytes) > maximum_file_size:
            return jsonify({
                "status": "FILE_TOO_LARGE",
                "message": "The uploaded file exceeds the 50 MB limit.",
            }), 413
        try:
            validate_submission_file(original_file_name, file_bytes)
        except ValueError as error:
            return jsonify({
                "status": "INVALID_FILE_TYPE",
                "message": str(error),
            }), 400
        prepared_uploads.append((original_file_name, file_bytes))

    replace_submission_id = request.form.get("replaceSubmissionId", "").strip()
    if replace_submission_id and not can_replace:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Only an Operator assigned to this process can replace an existing file.",
        }), 403
    if replace_submission_id and len(prepared_uploads) != 1:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Replacing a file requires exactly one uploaded replacement file.",
        }), 400
    uploader_name = current_user.display_name or current_user.username
    uploaded_results = []
    initial_sub_status = "SUBMITTED" if is_post_submit else "UPLOADED"
    now = utc_now_text()
    try:
        if replace_submission_id:
            original_file_name, file_bytes = prepared_uploads[0]
            replaced_res = submission_engine.replace_submission(
                request_id,
                replace_submission_id,
                original_file_name,
                file_bytes,
                uploader_name,
                initial_status=initial_sub_status,
                submitted_at=(now if is_post_submit else None),
            )
            replaced_res["uploadedBy"] = uploader_name
            uploaded_results.append(replaced_res)
        else:
            for original_file_name, file_bytes in prepared_uploads:
                uploaded_results.append(
                    submission_engine.upload(
                        request_id,
                        original_file_name,
                        file_bytes,
                        uploader_name,
                        initial_status=initial_sub_status,
                        submitted_at=(now if is_post_submit else None),
                    )
                )
                uploaded_results[-1]["uploadedBy"] = uploader_name
    except LookupError as error:
        return jsonify({
            "status": "NOT_FOUND",
            "message": str(error),
        }), 404
    except ValueError as error:
        return jsonify({
            "status": "UPLOAD_NOT_ALLOWED",
            "message": str(error),
        }), 409

    result = dict(uploaded_results[-1])
    result.setdefault("fileName", prepared_uploads[-1][0])
    db_path = _db_path_or_none()
    active_submissions = []
    previous_file_comments = []
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if db_path is not None:
            meta = load_request_metadata(request_id, database_path=db_path)
            existing_ids = list(meta.get("activeSubmissionIds") or [])
            if meta.get("activeSubmissionIds") is None:
                try:
                    prev_rows = connection.execute(
                        """
                        SELECT submission_id, status
                        FROM submissions
                        WHERE request_id = ? AND status IN ('UPLOADED', 'SUBMITTED')
                        ORDER BY version DESC
                        """,
                        (request_id,),
                    ).fetchall()
                    new_id_set = {item["submissionId"] for item in uploaded_results}
                    for prev in prev_rows:
                        if prev["submission_id"] not in new_id_set and prev["submission_id"] != replace_submission_id:
                            existing_ids.append(prev["submission_id"])
                            break
                except Exception:
                    pass
            if replace_submission_id:
                existing_ids = [sid for sid in existing_ids if sid != replace_submission_id]
            new_ids = [item["submissionId"] for item in uploaded_results]
            merged_ids = [sid for sid in existing_ids if sid not in new_ids] + new_ids
            try:
                uploaded_in_db = {
                    row["submission_id"]
                    for row in connection.execute(
                        "SELECT submission_id FROM submissions WHERE request_id = ? AND status IN ('UPLOADED', 'SUBMITTED')",
                        (request_id,),
                    ).fetchall()
                }
                if uploaded_in_db:
                    merged_ids = [sid for sid in merged_ids if sid in uploaded_in_db]
            except Exception:
                pass
            update_request_active_submissions(
                request_id,
                merged_ids,
                database_path=db_path,
            )
            selected_tpl_ids = list(meta.get("templateIds") or [])
            if meta.get("templateProfile") and meta["templateProfile"] not in selected_tpl_ids:
                selected_tpl_ids.append(meta["templateProfile"])
            matched_updates = {}
            req_product = request_row["product_code"] if request_row is not None else ""
            req_process = request_row["process_code"] if request_row is not None else ""
            for (original_file_name, file_bytes), uploaded_item in zip(prepared_uploads, uploaded_results):
                if not is_excel_submission_extension(Path(original_file_name).suffix):
                    continue
                try:
                    match_info = identify_submission_template(
                        file_bytes,
                        original_file_name,
                        req_product,
                        req_process,
                        selected_template_ids=selected_tpl_ids,
                    )
                except Exception:
                    current_app.logger.exception(
                        "Unable to identify template for submission %s.",
                        uploaded_item.get("submissionId"),
                    )
                    match_info = None
                if isinstance(match_info, dict):
                    matched_updates[uploaded_item["submissionId"]] = match_info
                    uploaded_item["matchedTemplate"] = match_info
            if "matchedTemplate" in uploaded_results[-1]:
                result["matchedTemplate"] = uploaded_results[-1]["matchedTemplate"]
            if matched_updates or replace_submission_id:
                update_submission_template_matches(
                    request_id,
                    updates=matched_updates,
                    remove_ids=[replace_submission_id] if replace_submission_id else None,
                    database_path=db_path,
                )
            active_submissions = _active_submissions_for_request(
                connection,
                request_id,
                role=current_user.approved_role,
            )
            previous_file_comments = load_previous_commented_submissions(
                connection,
                request_id,
                submission_comments=meta.get("submissionComments"),
            )

        record_audit(
            connection,
            current_user.user_id,
            "SUBMISSION_REPLACED" if replace_submission_id else "SUBMISSION_UPLOADED",
            "REQUEST",
            request_id,
            {
                "submissionId": result["submissionId"],
                "submissionIds": [item["submissionId"] for item in uploaded_results],
                "replacedSubmissionId": replace_submission_id or None,
                "fileName": result.get("fileName") or prepared_uploads[-1][0],
            },
            now,
        )
        request_dict = dict(request_row) if request_row is not None else {}
        group_id = request_dict.get("request_group_id")
        names_summary = ", ".join(
            item.get("fileName") or item["submissionId"]
            for item in uploaded_results[:3]
        )
        if is_post_submit:
            action_text = "replaced a submitted file with" if replace_submission_id else "added submitted file(s)"
            notify_request_participants(
                connection,
                {**request_dict, "request_id": group_id or request_id},
                "SUBMISSION_UPLOADED",
                "Submitted file updated",
                (
                    f"{uploader_name} {action_text} {names_summary} "
                    f"for {request_dict.get('process_name') or request_id}."
                ),
                exclude_user_id=current_user.user_id,
                include_owner=True,
                include_operator=bool(group_id),
                created_at=now,
            )
        elif group_id:
            co_operator = connection.execute(
                """
                SELECT 1
                FROM request_group_operators
                WHERE group_id = ? AND operator_user_id != ?
                LIMIT 1
                """,
                (group_id, current_user.user_id),
            ).fetchone()
            if co_operator is not None:
                notify_request_participants(
                    connection,
                    {**request_dict, "request_id": group_id},
                    "SUBMISSION_UPLOADED",
                    "New submission file uploaded",
                    (
                        f"{uploader_name} uploaded {names_summary} "
                        f"for {request_dict.get('process_name') or request_id}."
                    ),
                    exclude_user_id=current_user.user_id,
                    include_owner=False,
                    include_operator=True,
                    created_at=now,
                )
        connection.commit()

    result["uploaded"] = uploaded_results
    result["activeSubmissions"] = active_submissions
    result["previousFileComments"] = previous_file_comments
    result["canRemove"] = can_replace if is_post_submit else authorized
    result["canReplace"] = can_replace
    return jsonify(result), 201


@submission_blueprint.delete("/api/submissions/<string:submission_id>")
@require_role("OPERATOR", "ADMIN")
def delete_uploaded_submission(submission_id):
    """Remove an uploaded or pending-review submitted file before approval."""
    submission = submission_engine.get(submission_id)
    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    request_row, access_error = get_authorized_submission_request(submission)
    if access_error:
        return access_error
    if (
        request_row["status"] == "PENDING_REVIEW"
        and current_user.approved_role == "OPERATOR"
    ):
        with database.connect() as connection:
            if not operator_assigned_to_request(connection, dict(request_row), current_user.user_id):
                return jsonify({
                    "status": "FORBIDDEN",
                    "message": "Only Operators assigned to this process can delete submitted files.",
                }), 403
    try:
        removed = submission_engine.remove_uploaded_submission(
            submission_id,
            current_user.display_name,
        )
    except ValueError as error:
        return jsonify({
            "status": "DELETE_NOT_ALLOWED",
            "message": str(error),
        }), 409
    if removed is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    request_id = removed["request_id"]
    db_path = _db_path_or_none()
    now = utc_now_text()
    active_submissions = []
    previous_file_comments = []
    with database.connect() as connection:
        if db_path is not None:
            meta = load_request_metadata(request_id, database_path=db_path)
            existing_ids = list(meta.get("activeSubmissionIds") or [])
            remaining_ids = [sid for sid in existing_ids if sid != submission_id]
            update_request_active_submissions(
                request_id,
                remaining_ids,
                database_path=db_path,
            )
            update_submission_template_matches(
                request_id,
                remove_ids=[submission_id],
                database_path=db_path,
            )
            active_submissions = _active_submissions_for_request(
                connection,
                request_id,
                role=current_user.approved_role,
            )
            previous_file_comments = load_previous_commented_submissions(
                connection,
                request_id,
                submission_comments=meta.get("submissionComments"),
            )
        record_audit(
            connection,
            current_user.user_id,
            "SUBMISSION_REMOVED",
            "REQUEST",
            request_id,
            {"submissionId": submission_id, "fileName": removed.get("original_name")},
            now,
        )
        connection.commit()
    return jsonify({
        "status": "COMPLETED",
        "removedSubmissionId": submission_id,
        "activeSubmissions": active_submissions,
        "previousFileComments": previous_file_comments,
    }), 200


@submission_blueprint.post("/api/submissions/<string:submission_id>/comments")
@require_role("OWNER")
def add_submitted_file_comment(submission_id):
    """Allow the Request Owner to comment on a submitted file and notify assigned Operators."""
    submission = submission_engine.get(submission_id)
    if submission is None or submission.get("status") == "REMOVED":
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    request_row, access_error = get_authorized_submission_request(submission)
    if access_error:
        return access_error
    if str(request_row["created_by_user_id"]) != str(current_user.user_id):
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Only the Request Owner can comment on submitted files.",
        }), 403
    if submission.get("status") != "SUBMITTED":
        return jsonify({
            "status": "INVALID_STATE",
            "message": "Comments can only be added to submitted files.",
        }), 409

    payload = request.get_json(silent=True)
    raw_comment = payload.get("comment") if isinstance(payload, dict) else None
    if not isinstance(raw_comment, str) or not 1 <= len(raw_comment.strip()) <= 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter a comment of 1 to 1000 characters.",
        }), 400
    clean_comment = raw_comment.strip()
    now = utc_now_text()
    owner_name = current_user.display_name or current_user.username
    request_id = submission["request_id"]
    db_path = _db_path_or_none()
    comments = add_submission_comment(
        request_id,
        submission_id,
        current_user.user_id,
        owner_name,
        clean_comment,
        now,
        database_path=db_path,
    )
    meta = load_request_metadata(request_id, database_path=db_path) if db_path is not None else {}
    proc_op_ids = meta.get("assignedOperatorUserIds") or []

    request_dict = dict(request_row)
    group_id = request_dict.get("request_group_id")
    file_name = submission.get("original_name") or submission_id
    process_label = request_dict.get("process_name") or request_id
    preview_text = clean_comment[:160] + ("..." if len(clean_comment) > 160 else "")

    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO history (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                request_dict["status"],
                request_dict["status"],
                owner_name,
                now,
                f"Comment on {file_name}: {clean_comment}",
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "SUBMISSION_COMMENT_ADDED",
            "REQUEST",
            request_id,
            {
                "submissionId": submission_id,
                "fileName": file_name,
                "comment": clean_comment,
            },
            now,
        )
        notify_request_participants(
            connection,
            {**request_dict, "request_id": group_id or request_id},
            "SUBMISSION_COMMENT_ADDED",
            "Owner commented on submitted file",
            f"{owner_name} commented on {file_name} ({process_label}): {preview_text}",
            exclude_user_id=current_user.user_id,
            include_owner=False,
            include_operator=not bool(proc_op_ids),
            extra_user_ids=proc_op_ids,
            created_at=now,
        )
        connection.commit()

    return jsonify({
        "status": "CREATED",
        "submissionId": submission_id,
        "comments": comments,
    }), 201
@submission_blueprint.post(
    "/api/submissions/"
    "<string:submission_id>/submit"
)
@require_role(
    "OPERATOR",
    "ADMIN",
)
def submit_submission(
    submission_id,
):
    submission = (
        submission_engine.get(
            submission_id
        )
    )

    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Submission was not found."
            ),
        }), 404
    request_data, access_error = get_authorized_submission_request(submission)
    if access_error:
        return access_error
    if (
        request_data is not None
        and "request_group_id" in request_data.keys()
        and request_data["request_group_id"]
    ):
        return jsonify({
            "status": "SUBMIT_NOT_ALLOWED",
            "message": "Submit the full Request instead of an individual process.",
        }), 409

    payload = request.get_json(silent=True)
    if payload is not None and not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Submission payload must be a JSON object.",
        }), 400
    operator_note = str((payload or {}).get("note") or "").strip()
    if len(operator_note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Operator note cannot exceed 1000 characters.",
        }), 400

    try:
        with database.connect() as connection:
            active_rows = _active_submissions_for_request(
                connection,
                submission["request_id"],
                role=current_user.approved_role,
            )
            submit_ids = [
                row["submission_id"]
                for row in active_rows
                if row["status"] == "UPLOADED"
            ]
            if submission_id not in submit_ids:
                submit_ids = [submission_id]
                allowed_map = None
            else:
                allowed_map = {submission["request_id"]: set(submit_ids)}
        result_list = submission_engine.submit_many(
            submit_ids,
            current_user.display_name,
            allowed_submission_ids_by_request=allowed_map,
        )
        result = result_list[0] if result_list else None
    except ValueError as error:
        return jsonify({
            "status": "SUBMIT_NOT_ALLOWED",
            "message": str(error),
        }), 409

    if result is None:
        return jsonify({
            "status": "SUBMIT_FAILED",
            "message": (
                "Unable to submit the "
                "Excel file for review."
            ),
        }), 409

    now = utc_now_text()
    db_path = _db_path_or_none()
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (submission["request_id"],),
        ).fetchone()
        if request_row is not None:
            request_data = dict(request_row)
            if operator_note:
                connection.execute(
                    """
                    INSERT INTO history
                        (request_id, old_status, new_status, changed_by, changed_at, note)
                    VALUES (?, 'PENDING_REVIEW', 'PENDING_REVIEW', ?, ?, ?)
                    """,
                    (
                        submission["request_id"],
                        current_user.display_name,
                        now,
                        f"Operator note: {operator_note}",
                    ),
                )
            audit_details = {"submissionId": submission_id}
            if operator_note:
                audit_details["operatorNote"] = operator_note
            record_audit(
                connection,
                current_user.user_id,
                "SUBMISSION_SENT_FOR_REVIEW",
                "REQUEST",
                submission["request_id"],
                audit_details,
                now,
            )
            notify_request_participants(
                connection,
                request_data,
                "PENDING_REVIEW",
                "Request ready for review",
                f"{submission['request_id']} has a new submission pending review.",
                exclude_user_id=current_user.user_id,
                created_at=now,
            )
            connection.commit()

    if db_path is not None and operator_note:
        update_request_operator_note(
            submission["request_id"],
            operator_note,
            database_path=db_path,
        )

    return jsonify(result), 200


@submission_blueprint.post(
    "/api/request-groups/"
    "<string:group_id>/submit"
)
@require_role(
    "OPERATOR",
    "ADMIN",
)
def submit_request_group(group_id):
    payload = request.get_json(silent=True)
    if payload is not None and not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Submission payload must be a JSON object.",
        }), 400
    operator_note = str((payload or {}).get("note") or "").strip()
    if len(operator_note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Operator note cannot exceed 1000 characters.",
        }), 400
    raw_process_notes = (payload or {}).get("processNotes")
    clean_process_notes = {}
    if raw_process_notes is not None:
        if not isinstance(raw_process_notes, dict):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Process notes must be an object.",
            }), 400
        for raw_req_id, raw_proc_note in raw_process_notes.items():
            if not isinstance(raw_req_id, str) or not raw_req_id.strip():
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Each process note key must be a valid request ID.",
                }), 400
            if raw_proc_note is not None and not isinstance(raw_proc_note, str):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Each process note must be text.",
                }), 400
            cleaned_proc_note = (raw_proc_note or "").strip()
            if len(cleaned_proc_note) > 1000:
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Operator note cannot exceed 1000 characters.",
                }), 400
            clean_process_notes[raw_req_id.strip()] = cleaned_proc_note

    now = utc_now_text()
    db_path = _db_path_or_none()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id=?",
            (group_id,),
        ).fetchone()
        if group is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        if (
            current_user.approved_role == "OPERATOR"
            and not operator_assigned_to_group(
                connection,
                group_id,
                current_user.user_id,
            )
        ):
            return jsonify({
                "status": "FORBIDDEN",
                "message": "This request is assigned to another Operator.",
            }), 403
        if group["status"] in ("APPROVED", "CANCELLED"):
            return jsonify({
                "status": "CONFLICT",
                "message": "This Request is already closed.",
            }), 409
        processes = connection.execute(
            """
            SELECT p.process_order, p.request_id, p.process_name,
                   p.requires_excel, r.status, r.request_group_id,
                   r.assigned_operator_user_id
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id=?
            ORDER BY p.process_order
            """,
            (group_id,),
        ).fetchall()
        open_processes = [
            process
            for process in processes
            if process["status"] in ("PENDING_REQUEST", "REJECTED")
        ]
        if not open_processes:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "There are no open processes to submit for this Request.",
            }), 400
        open_by_id = {process["request_id"]: process for process in open_processes}
        if any(
            req_id not in open_by_id
            or (
                current_user.approved_role == "OPERATOR"
                and not operator_assigned_to_request(connection, dict(open_by_id[req_id]), current_user.user_id)
            )
            for req_id in clean_process_notes
        ):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Submission notes can only target your assigned open processes.",
            }), 400
        excel_open_processes = [
            process for process in open_processes if process["requires_excel"]
        ]
        submission_rows = []
        allowed_map = {}
        latest_by_request = {}
        active_by_request = {}
        for process in excel_open_processes:
            req_id = process["request_id"]
            active_rows = _active_submissions_for_request(
                connection,
                req_id,
                role=current_user.approved_role,
            )
            uploaded_active = [
                row for row in active_rows if row["status"] == "UPLOADED"
            ]
            if uploaded_active:
                submission_rows.extend(uploaded_active)
                allowed_map[req_id] = {row["submission_id"] for row in uploaded_active}
                latest_by_request[req_id] = uploaded_active[0]["submission_id"]
                active_by_request[req_id] = sorted(row["submission_id"] for row in uploaded_active)
        previously_submitted_files = sum(
            row["status"] == "SUBMITTED"
            for process in processes if process["status"] == "PENDING_REVIEW"
            for row in _active_submissions_for_request(
                connection, process["request_id"], role=current_user.approved_role
            )
        )
        if excel_open_processes and not submission_rows and not previously_submitted_files:
            return jsonify({
                "status": "FILES_REQUIRED",
                "message": "Upload a file for at least one process before submitting.",
            }), 400
        if isinstance(payload, dict) and "expectedSubmissionIds" in payload:
            raw_expected = payload.get("expectedSubmissionIds")
            if not isinstance(raw_expected, dict):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Expected submission map must be an object.",
                }), 400
            mismatch = False
            expected_req_keys = {str(k) for k, v in raw_expected.items() if v}
            if expected_req_keys != set(latest_by_request.keys()):
                mismatch = True
            else:
                for req_id, expected_val in raw_expected.items():
                    if not expected_val:
                        continue
                    if isinstance(expected_val, list):
                        if sorted(str(x) for x in expected_val if x) != active_by_request.get(str(req_id), []):
                            mismatch = True
                            break
                    elif str(expected_val) != latest_by_request.get(str(req_id)):
                        mismatch = True
                        break
            if mismatch:
                return jsonify({
                    "status": "STALE_SUBMISSIONS",
                    "message": (
                        "Another Operator uploaded a newer file for this Request. "
                        "Refresh to review the latest files before submitting."
                    ),
                }), 409

        submitted = []
        if submission_rows:
            try:
                submitted = submission_engine.submit_many(
                    [submission["submission_id"] for submission in submission_rows],
                    current_user.display_name,
                    connection=connection,
                    allowed_submission_ids_by_request=allowed_map,
                )
            except ValueError as error:
                connection.rollback()
                return jsonify({
                    "status": "SUBMIT_NOT_ALLOWED",
                    "message": str(error),
                }), 409
            if submitted is None:
                connection.rollback()
                return jsonify({
                    "status": "SUBMIT_FAILED",
                    "message": "Unable to submit all process files for review.",
                }), 409

        submitted_request_ids = {
            submission["request_id"] for submission in submission_rows
        }
        for process in open_processes:
            if process["request_id"] in submitted_request_ids:
                continue
            cursor = connection.execute(
                """
                UPDATE requests
                SET status='PENDING_REVIEW'
                WHERE request_id=? AND status=?
                """,
                (process["request_id"], process["status"]),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                return jsonify({
                    "status": "CONFLICT",
                    "message": (
                        "This request changed while it was being submitted. "
                        "Refresh and try again."
                    ),
                }), 409
            note = (
                "Submitted with Request (Excel file not required)."
                if not process["requires_excel"]
                else "Submitted with Request without an Excel file."
            )
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, ?, 'PENDING_REVIEW', ?, ?, ?)
                """,
                (
                    process["request_id"],
                    process["status"],
                    current_user.display_name,
                    now,
                    note,
                ),
            )

        connection.execute(
            "UPDATE request_groups SET status='PENDING_REVIEW' WHERE group_id=?",
            (group_id,),
        )
        for proc_req_id, proc_note in clean_process_notes.items():
            if not proc_note:
                continue
            proc_name = open_by_id[proc_req_id]["process_name"]
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, 'PENDING_REVIEW', 'PENDING_REVIEW', ?, ?, ?)
                """,
                (
                    proc_req_id,
                    current_user.display_name,
                    now,
                    f"Operator note ({proc_name}): {proc_note}",
                ),
            )
        if operator_note and open_processes:
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, 'PENDING_REVIEW', 'PENDING_REVIEW', ?, ?, ?)
                """,
                (
                    open_processes[0]["request_id"],
                    current_user.display_name,
                    now,
                    f"Operator note: {operator_note}",
                ),
            )
        file_count = len(submission_rows) + previously_submitted_files
        notify_request_participants(
            connection,
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            },
            "REQUEST_GROUP_PENDING_REVIEW",
            "Request ready for review",
            f"Request {group_id} was submitted for review "
            f"({file_count} file(s) uploaded, {len(processes)} process(es) total).",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        audit_details = {
            "submissionCount": len(submitted),
            "processCount": len(open_processes),
        }
        if operator_note:
            audit_details["operatorNote"] = operator_note
        if clean_process_notes:
            audit_details["processOperatorNotes"] = clean_process_notes
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_GROUP_SUBMITTED",
            "REQUEST_GROUP",
            group_id,
            audit_details,
            now,
        )
        connection.commit()
    if db_path is not None:
        for proc_req_id, proc_note in clean_process_notes.items():
            update_request_operator_note(
                proc_req_id,
                proc_note,
                database_path=db_path,
            )
        if operator_note:
            update_group_operator_note(
                group_id,
                operator_note,
                database_path=db_path,
            )
    return jsonify({
        "status": "PENDING_REVIEW",
        "groupId": group_id,
        "submissionCount": len(submitted),
        "remainingProcessCount": 0,
        "processCount": len(open_processes),
        "submissions": submitted,
    }), 200


@submission_blueprint.post(
    "/api/request-groups/"
    "<string:group_id>/processes/<string:request_id>/submit"
)
@require_role(
    "OPERATOR",
    "ADMIN",
)
def submit_request_group_process(group_id, request_id):
    payload = request.get_json(silent=True)
    if payload is not None and not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Submission payload must be a JSON object.",
        }), 400
    operator_note = str((payload or {}).get("note") or "").strip()
    if len(operator_note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Operator note cannot exceed 1000 characters.",
        }), 400
    has_expected_ids = isinstance(payload, dict) and "expectedSubmissionIds" in payload
    raw_expected = payload.get("expectedSubmissionIds") if has_expected_ids else None
    if has_expected_ids:
        if not isinstance(raw_expected, list) or any(
            not isinstance(item, str) or not item.strip()
            for item in raw_expected
        ):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Expected submission IDs must be a list of submission IDs.",
            }), 400

    now = utc_now_text()
    db_path = _db_path_or_none()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id=?",
            (group_id,),
        ).fetchone()
        if group is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        if (
            current_user.approved_role == "OPERATOR"
            and not operator_assigned_to_group(
                connection,
                group_id,
                current_user.user_id,
            )
        ):
            return jsonify({
                "status": "FORBIDDEN",
                "message": "This request is assigned to another Operator.",
            }), 403
        if group["status"] in ("APPROVED", "CANCELLED"):
            return jsonify({
                "status": "CONFLICT",
                "message": "This Request is already closed.",
            }), 409
        process = connection.execute(
            """
            SELECT p.process_order, p.request_id, p.process_name,
                   p.requires_excel, r.status, r.request_group_id,
                   r.assigned_operator_user_id
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id=? AND p.request_id=?
            """,
            (group_id, request_id),
        ).fetchone()
        if process is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Process was not found in this Request.",
            }), 404
        if process["status"] not in ("PENDING_REQUEST", "REJECTED"):
            return jsonify({
                "status": "CONFLICT",
                "message": "This process is not waiting for submission.",
            }), 409

        active_rows = _active_submissions_for_request(
            connection,
            request_id,
            role=current_user.approved_role,
        )
        uploaded_active = [
            row for row in active_rows if row["status"] == "UPLOADED"
        ]
        submitted = []
        if process["requires_excel"]:
            if not uploaded_active:
                return jsonify({
                    "status": "FILES_REQUIRED",
                    "message": "Upload a file for this process before submitting.",
                }), 400
            if has_expected_ids:
                expected_sorted = sorted(item.strip() for item in raw_expected)
                actual_sorted = sorted(row["submission_id"] for row in uploaded_active)
                if expected_sorted != actual_sorted:
                    return jsonify({
                        "status": "STALE_SUBMISSIONS",
                        "message": (
                            "Another Operator uploaded or removed a file for this process. "
                            "Refresh to review the latest files before submitting."
                        ),
                    }), 409

        if uploaded_active:
            try:
                submitted = submission_engine.submit_many(
                    [row["submission_id"] for row in uploaded_active],
                    current_user.display_name,
                    connection=connection,
                    allowed_submission_ids_by_request={
                        request_id: {row["submission_id"] for row in uploaded_active},
                    },
                )
            except ValueError as error:
                connection.rollback()
                return jsonify({
                    "status": "SUBMIT_NOT_ALLOWED",
                    "message": str(error),
                }), 409
            if submitted is None:
                connection.rollback()
                return jsonify({
                    "status": "SUBMIT_FAILED",
                    "message": "Unable to submit process files for review.",
                }), 409
        else:
            cursor = connection.execute(
                """
                UPDATE requests
                SET status='PENDING_REVIEW'
                WHERE request_id=? AND status=?
                """,
                (request_id, process["status"]),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                return jsonify({
                    "status": "CONFLICT",
                    "message": (
                        "This process changed while it was being submitted. "
                        "Refresh and try again."
                    ),
                }), 409
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, ?, 'PENDING_REVIEW', ?, ?, ?)
                """,
                (
                    request_id,
                    process["status"],
                    current_user.display_name,
                    now,
                    "Submitted for review (Excel file not required).",
                ),
            )

        if operator_note:
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, 'PENDING_REVIEW', 'PENDING_REVIEW', ?, ?, ?)
                """,
                (
                    request_id,
                    current_user.display_name,
                    now,
                    f"Operator note ({process['process_name']}): {operator_note}",
                ),
            )

        all_processes = connection.execute(
            """
            SELECT p.request_id, r.status
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id=?
            ORDER BY p.process_order
            """,
            (group_id,),
        ).fetchall()
        remaining_open = [
            proc for proc in all_processes
            if proc["status"] in ("PENDING_REQUEST", "REJECTED")
        ]
        remaining_count = len(remaining_open)
        if remaining_count == 0:
            group_status = "PENDING_REVIEW"
            connection.execute(
                "UPDATE request_groups SET status='PENDING_REVIEW' WHERE group_id=?",
                (group_id,),
            )
            file_count = sum(
                row["status"] == "SUBMITTED"
                for proc in all_processes
                for row in _active_submissions_for_request(
                    connection, proc["request_id"], role=current_user.approved_role
                )
            )
            notify_request_participants(
                connection,
                {
                    "request_id": group_id,
                    "request_group_id": group_id,
                    "created_by_user_id": group["created_by_user_id"],
                    "assigned_operator_user_id": group["assigned_operator_user_id"],
                },
                "REQUEST_GROUP_PENDING_REVIEW",
                "Request ready for review",
                f"Request {group_id} was submitted for review "
                f"({file_count} file(s) uploaded, {len(all_processes)} process(es) total).",
                exclude_user_id=current_user.user_id,
                created_at=now,
            )
        else:
            group_status = (
                "REJECTED"
                if any(proc["status"] == "REJECTED" for proc in remaining_open)
                else "PENDING_REQUEST"
            )
            connection.execute(
                "UPDATE request_groups SET status=? WHERE group_id=?",
                (group_status, group_id),
            )
            notify_request_participants(
                connection,
                {
                    "request_id": group_id,
                    "request_group_id": group_id,
                    "created_by_user_id": group["created_by_user_id"],
                },
                "REQUEST_GROUP_PENDING_REVIEW",
                "Process submitted for review",
                f"Request {group_id}: {process['process_name']} was submitted for review "
                f"({remaining_count} process(es) remaining).",
                exclude_user_id=current_user.user_id,
                include_operator=False,
                created_at=now,
            )

        record_audit(
            connection,
            current_user.user_id,
            "PROCESS_SUBMITTED",
            "REQUEST_GROUP",
            group_id,
            {
                "requestId": request_id,
                "processName": process["process_name"],
                "submissionCount": len(submitted),
                "remainingProcessCount": remaining_count,
            },
            now,
        )
        connection.commit()

    if db_path is not None and operator_note:
        update_request_operator_note(
            request_id,
            operator_note,
            database_path=db_path,
        )

    return jsonify({
        "status": "PENDING_REVIEW",
        "groupStatus": group_status,
        "groupId": group_id,
        "requestId": request_id,
        "submissionCount": len(submitted),
        "remainingProcessCount": remaining_count,
        "submissions": submitted,
    }), 200


@submission_blueprint.get(
    "/api/submissions/"
    "<string:submission_id>/preview"
)
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_submission(
    submission_id,
):
    submission = (
        submission_engine.get(
            submission_id
        )
    )

    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Submission was not found."
            ),
        }), 404
    _, access_error = get_authorized_submission_request(
        submission, allow_commented_removed=True
    )
    if access_error:
        return access_error

    sheet_name = request.args.get(
        "sheet",
        "",
    ).strip()

    start_row_text = request.args.get(
        "start",
        "1",
    )

    end_row_text = request.args.get(
        "end",
        "200",
    )

    try:
        start_row = max(
            int(start_row_text),
            1,
        )

        end_row = min(
            max(
                int(end_row_text),
                start_row,
            ),
            start_row + 499,
        )
    except ValueError:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Preview row numbers "
                "must be integers."
            ),
        }), 400

    try:
        result = (
            submission_engine.preview(
                submission_id,
                sheet=(
                    sheet_name
                    if sheet_name
                    else None
                ),
                start=start_row,
                end=end_row,
            )
        )
    except FileNotFoundError:
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": (
                "The submission file "
                "was not found on the server."
            ),
        }), 404
    except Exception:
        current_app.logger.exception(
            "Unable to preview submission %s.",
            submission_id,
        )
        return jsonify({
            "status": "PREVIEW_FAILED",
            "message": (
                "Unable to preview the submission file."
            ),
        }), 422

    if result is None:
        return jsonify({
            "status": "PREVIEW_FAILED",
            "message": (
                "Unable to generate "
                "the file preview."
            ),
        }), 422

    return jsonify(result), 200


@submission_blueprint.get(
    "/api/submissions/<string:submission_id>/preview/file"
)
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_submission_file(submission_id):
    """Serve allowlisted image and PDF submissions inline with restrictive CSP."""
    submission = submission_engine.get(submission_id)
    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    _, access_error = get_authorized_submission_request(
        submission, allow_commented_removed=True
    )
    if access_error:
        return access_error

    file_path = resolve_submission_file(submission)
    if file_path is None or not file_path.is_file():
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": "The submission file was not found on the server.",
        }), 404

    ext = file_path.suffix.lower()
    mime_type = INLINE_PREVIEW_MIME_TYPES.get(ext)
    if not mime_type:
        return jsonify({
            "status": "UNSUPPORTED_PREVIEW",
            "message": "Inline file preview is only supported for images and PDF files.",
        }), 415

    response = send_file(
        file_path,
        mimetype=mime_type,
        as_attachment=False,
        download_name=get_original_file_name(submission, file_path),
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if ext == ".pdf":
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; object-src 'self'; frame-ancestors 'self'"
        )
    else:
        response.headers["Content-Security-Policy"] = "sandbox"
    return response


@submission_blueprint.get(
    "/api/submissions/<string:submission_id>/preview/images/<int:image_index>"
)
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_submission_image(submission_id, image_index):
    submission = submission_engine.get(submission_id)
    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    _, access_error = get_authorized_submission_request(
        submission, allow_commented_removed=True
    )
    if access_error:
        return access_error

    sheet_name = request.args.get("sheet", "").strip()
    if not sheet_name:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A worksheet name is required.",
        }), 400
    try:
        image = submission_engine.preview_image(
            submission_id,
            sheet_name,
            image_index,
        )
    except KeyError:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The worksheet was not found.",
        }), 404
    except IndexError:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The embedded image was not found.",
        }), 404
    except FileNotFoundError:
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": "The Excel submission file was not found on the server.",
        }), 404
    except Exception:
        current_app.logger.exception(
            "Unable to preview image %s for submission %s.",
            image_index,
            submission_id,
        )
        return jsonify({
            "status": "IMAGE_PREVIEW_FAILED",
            "message": "Unable to preview the embedded image.",
        }), 422
    if image is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Submission was not found.",
        }), 404
    response = send_file(
        BytesIO(image["data"]),
        mimetype=image["mimetype"],
        max_age=0,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def resolve_submission_file(
    submission,
):
    possible_path_fields = (
        "stored_path",
        "stored_file_path",
        "storage_path",
        "file_path",
        "path",
    )

    stored_value = None

    for field_name in possible_path_fields:
        if (
            field_name in submission
            and submission[field_name]
        ):
            stored_value = submission[
                field_name
            ]

            break

    if not stored_value:
        return None

    allowed_root = Path(
        getattr(submission_engine, "storage", STORAGE_PATH)
    )
    file_path = Path(stored_value)

    if not file_path.is_absolute():
        possible_project_path = (
            PROJECT_ROOT
            / file_path
        )

        possible_storage_path = (
            allowed_root
            / file_path
        )

        if possible_storage_path.exists():
            file_path = possible_storage_path
        elif possible_project_path.exists():
            file_path = possible_project_path
        else:
            file_path = possible_storage_path

    try:
        return resolve_path_within(allowed_root, file_path)
    except ValueError:
        if file_path.is_absolute() or PureWindowsPath(str(stored_value)).is_absolute():
            tail = legacy_submission_tail(stored_value)
            if tail is not None:
                try:
                    return resolve_path_within(allowed_root, allowed_root / tail)
                except ValueError:
                    return None
        return None


def get_original_file_name(
    submission,
    file_path,
):
    possible_name_fields = (
        "original_name",
        "original_file_name",
        "file_name",
        "filename",
    )

    for field_name in possible_name_fields:
        if (
            field_name in submission
            and submission[field_name]
        ):
            return sanitize_download_name(
                submission[field_name],
                file_path.name,
            )

    return sanitize_download_name(file_path.name, "submission")


@submission_blueprint.get(
    "/api/submissions/"
    "<string:submission_id>/download"
)
@require_role("OWNER", "OPERATOR", "ADMIN")
def download_submission(
    submission_id,
):
    submission = (
        submission_engine.get(
            submission_id
        )
    )

    if submission is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Submission was not found."
            ),
        }), 404
    _, access_error = get_authorized_submission_request(submission)
    if access_error:
        return access_error

    file_path = resolve_submission_file(
        submission
    )

    if (
        file_path is None
        or not file_path.exists()
        or not file_path.is_file()
    ):
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": (
                "The Excel submission file "
                "was not found on the server."
            ),
        }), 404

    response = send_file(
        file_path,
        as_attachment=True,
        download_name=(
            get_original_file_name(
                submission,
                file_path,
            )
        ),
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response
