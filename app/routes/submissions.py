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
from app.routes.requests import (
    forbidden_other_owner_response,
    owner_owns_request_in_connection,
)
from app.security import resolve_path_within, sanitize_download_name
from src.database import DATABASE_PATH, Database, get_application_root
from src.activity import (
    notify_request_participants,
    operator_assigned_to_group,
    operator_assigned_to_request,
    record_audit,
    utc_now_text,
)
from src.excel_safety import safe_load_workbook, validate_ooxml_archive
from src.submission_engine import (
    SubmissionEngine,
    legacy_submission_tail,
)
from src.chipping_form_parser import (
    detect_chipping_worksheet,
    parse_chipping_workbook,
)
from src.process_template_engine import CONFIG_SHEET_NAME, is_image_sheet
from src.request_metadata_store import load_request_metadata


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


def get_authorized_submission_request(submission):
    role = getattr(current_user, "approved_role", None)
    if role not in ("ADMIN", "OWNER", "OPERATOR"):
        return None, (jsonify({
            "status": "FORBIDDEN",
            "message": "Permission denied.",
        }), 403)

    if (
        role == "OWNER"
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
        if request_row is not None and role == "OWNER":
            if not owner_owns_request_in_connection(connection, dict(request_row)):
                return None, forbidden_other_owner_response()
        authorized = (
            request_row is not None
            and (
                role in ("ADMIN", "OWNER")
                or (
                    role == "OPERATOR"
                    and operator_assigned_to_request(
                        connection,
                        dict(request_row),
                        current_user.user_id,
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
            "message": "The Excel submission file was not found on the server.",
        }), 404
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
        if chipping_summary is None:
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
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        authorized = (
            request_row is not None
            and (
                current_user.approved_role != "OPERATOR"
                or operator_assigned_to_request(
                    connection,
                    dict(request_row),
                    current_user.user_id,
                )
            )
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
                "message": "You can only upload files to requests assigned to you.",
            }), 403

    if request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
        return jsonify({
            "status": "UPLOAD_NOT_ALLOWED",
            "message": "A file can only be uploaded before the request is submitted for review.",
        }), 409

    uploaded_file = request.files.get(
        "file"
    )

    if uploaded_file is None:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "An Excel file is required."
            ),
        }), 400

    original_file_name = (
        uploaded_file.filename or ""
    ).strip()

    if not original_file_name:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "The uploaded file does not "
                "have a valid filename."
            ),
        }), 400

    file_extension = (
        Path(original_file_name)
        .suffix
        .lower()
    )

    if file_extension not in (
        ".xlsx",
        ".xlsm",
    ):
        return jsonify({
            "status": "INVALID_FILE_TYPE",
            "message": (
                "Only .xlsx and .xlsm "
                "files are supported."
            ),
        }), 400

    file_bytes = uploaded_file.read()

    if not file_bytes:
        return jsonify({
            "status": "EMPTY_FILE",
            "message": (
                "The uploaded file is empty."
            ),
        }), 400

    maximum_file_size = (
        50 * 1024 * 1024
    )

    if len(file_bytes) > maximum_file_size:
        return jsonify({
            "status": "FILE_TOO_LARGE",
            "message": (
                "The uploaded file exceeds "
                "the 50 MB limit."
            ),
        }), 413

    try:
        validate_ooxml_archive(
            file_bytes,
            allow_macros=(file_extension == ".xlsm"),
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_FILE_TYPE",
            "message": str(error),
        }), 400

    try:
        result = submission_engine.upload(
            request_id,
            original_file_name,
            file_bytes,
            current_user.display_name,
        )
    except ValueError as error:
        return jsonify({
            "status": "UPLOAD_NOT_ALLOWED",
            "message": str(error),
        }), 409

    now = utc_now_text()
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        record_audit(
            connection,
            current_user.user_id,
            "SUBMISSION_UPLOADED",
            "REQUEST",
            request_id,
            {
                "submissionId": result["submissionId"],
                "fileName": original_file_name,
            },
            now,
        )
        request_dict = dict(request_row) if request_row is not None else {}
        group_id = request_dict.get("request_group_id")
        if group_id:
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
                    "New Excel file uploaded",
                    (
                        f"{current_user.display_name} uploaded {original_file_name} "
                        f"(v{result.get('version', 1)}) for "
                        f"{request_dict.get('process_name') or request_id}."
                    ),
                    exclude_user_id=current_user.user_id,
                    include_owner=False,
                    include_operator=True,
                    created_at=now,
                )
        connection.commit()

    return jsonify(result), 201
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

    try:
        result = submission_engine.submit(
            submission_id,
            current_user.display_name,
        )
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
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (submission["request_id"],),
        ).fetchone()
        if request_row is not None:
            request_data = dict(request_row)
            record_audit(
                connection,
                current_user.user_id,
                "SUBMISSION_SENT_FOR_REVIEW",
                "REQUEST",
                submission["request_id"],
                {"submissionId": submission_id},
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
    now = utc_now_text()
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
        processes = connection.execute(
            """
            SELECT p.process_order, p.request_id, p.process_name,
                   p.requires_excel, r.status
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
        excel_open_processes = [
            process for process in open_processes if process["requires_excel"]
        ]
        submission_rows = []
        for process in excel_open_processes:
            submission = connection.execute(
                """
                SELECT submission_id, request_id, status
                FROM submissions
                WHERE request_id=?
                ORDER BY version DESC
                LIMIT 1
                """,
                (process["request_id"],),
            ).fetchone()
            if submission is not None and submission["status"] == "UPLOADED":
                submission_rows.append(submission)
        if excel_open_processes and not submission_rows:
            return jsonify({
                "status": "FILES_REQUIRED",
                "message": "Upload a file for at least one process before submitting.",
            }), 400
        payload = request.get_json(silent=True)
        if isinstance(payload, dict) and "expectedSubmissionIds" in payload:
            raw_expected = payload.get("expectedSubmissionIds")
            if not isinstance(raw_expected, dict):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Expected submission map must be an object.",
                }), 400
            expected_ids = {str(k): str(v) for k, v in raw_expected.items() if v}
            actual_ids = {
                str(submission["request_id"]): str(submission["submission_id"])
                for submission in submission_rows
            }
            if expected_ids != actual_ids:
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
            """
            UPDATE request_groups
            SET status='PENDING_REVIEW'
            WHERE group_id=?
            """,
            (group_id,),
        )
        ready_message = (
            f"Request {group_id} was submitted for review "
            f"({len(submitted)} file(s) uploaded, "
            f"{len(open_processes)} process(es) total)."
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
            ready_message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_GROUP_SUBMITTED",
            "REQUEST_GROUP",
            group_id,
            {
                "submissionCount": len(submitted),
                "processCount": len(open_processes),
            },
            now,
        )
        connection.commit()
    return jsonify({
        "status": "PENDING_REVIEW",
        "groupId": group_id,
        "submissionCount": len(submitted),
        "processCount": len(open_processes),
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
    _, access_error = get_authorized_submission_request(submission)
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
                "The Excel submission file "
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
                "Unable to preview the Excel workbook."
            ),
        }), 422

    if result is None:
        return jsonify({
            "status": "PREVIEW_FAILED",
            "message": (
                "Unable to generate "
                "the Excel preview."
            ),
        }), 422

    return jsonify(result), 200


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
    _, access_error = get_authorized_submission_request(submission)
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

    return sanitize_download_name(file_path.name, "submission.xlsx")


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