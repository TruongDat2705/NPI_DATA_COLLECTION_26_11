
from datetime import datetime
from contextlib import nullcontext
import uuid
import json

from src.request_metadata_store import (
    extract_commented_removed_submissions,
    load_group_metadata,
    load_request_metadata,
    normalize_process_notes,
    save_request_metadata,
)


class RequestConflictError(Exception):
    pass


class RequestEngine:
    def __init__(self, db):
        self.db = db
    def create(self, payload, connection=None):
        owns_connection = connection is None
        connection_context = (
            self.db.connect()
            if owns_connection
            else nullcontext(connection)
        )
        now = datetime.now().isoformat(
            timespec="seconds"
        )

        request_id = (
            "REQ-"
            + datetime.now().strftime("%Y%m%d")
            + "-"
            + uuid.uuid4().hex[:6].upper()
        )

        extra_fields = payload.get("extraFields")
        field_labels = payload.get("fieldLabels")
        laserscribe = payload.get("laserscribe") or ""
        template_profile = payload.get("templateProfile") or ""
        with connection_context as connection:
            connection.execute(
                """
                INSERT INTO requests
                (
                    request_id, package_code, product_code, product_name,
                    process_code, process_name, lot_id, quantity, due_date,
                    note, status, created_by, created_by_user_id, created_at,
                    assigned_operator_user_id, assigned_operator_name,
                    build, priority
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_REQUEST',
                        ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    payload["packageCode"],
                    payload["productCode"],
                    payload.get("productName", ""),
                    payload["processCode"],
                    payload.get("processName", payload["processCode"]),
                    payload.get("lotId", ""),
                    payload.get("quantity", ""),
                    payload.get("dueDate", ""),
                    payload.get("note", ""),
                    payload.get("createdBy", "Project Owner"),
                    payload.get("createdByUserId"),
                    now,
                    payload.get("assignedOperatorUserId"),
                    payload.get("assignedOperatorName", ""),
                    payload.get("build"),
                    payload.get("priority"),
                ),
            )

            for item in payload.get(
                "items",
                [],
            ):
                connection.execute(
                    """
                    INSERT INTO request_items
                    (
                        request_id,
                        data_code,
                        data_name,
                        data_type,
                        sample_level,
                        sample_size,
                        lsl,
                        target,
                        usl,
                        expected_value,
                        standard_unit,
                        spec_revision
                    )
                    VALUES
                    (
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?,
                        ?
                    )
                    """,
                    (
                        request_id,
                        item.get("DataCode"),
                        item.get("DataName"),
                        item.get("DataType"),
                        item.get("SampleLevel"),
                        str(
                            item.get("SampleSize")
                            or ""
                        ),
                        item.get("LSL"),
                        item.get("Target"),
                        item.get("USL"),
                        item.get(
                            "ExpectedValue"
                        ),
                        item.get(
                            "StandardUnit"
                        ),
                        item.get("Revision"),
                    ),
                )

            connection.execute(
                """
                INSERT INTO history
                (
                    request_id,
                    old_status,
                    new_status,
                    changed_by,
                    changed_at,
                    note
                )
                VALUES
                (
                    ?,
                    '',
                    'PENDING_REQUEST',
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    request_id,
                    payload.get(
                        "createdBy",
                        "Project Owner",
                    ),
                    now,
                    (
                        "Assigned to Operator: "
                        + payload.get(
                            "assignedOperatorName",
                            "",
                        )
                    ),
                ),
            )

            if owns_connection:
                connection.commit()

        if owns_connection:
            save_request_metadata(
                request_id,
                laserscribe=laserscribe,
                extra_fields=extra_fields,
                template_profile=template_profile,
                field_labels=field_labels,
                database_path=self.db.database_path,
            )

        return (
            self.get(request_id)
            if owns_connection
            else {"request_id": request_id}
        )
    def list(
        self,
        product="",
        status="",
    ):
        statuses = [
            item.strip().upper()
            for item in str(status or "").split(",")
            if item.strip()
        ]
        product_text = str(product or "")
        statuses_json = json.dumps(statuses)
        with self.db.connect() as c:
            rows = [
                dict(r)
                for r in c.execute(
                    """
                    SELECT *
                    FROM requests
                    WHERE (
                        ? = ''
                        OR UPPER(product_code) = UPPER(?)
                        OR UPPER(product_name) LIKE UPPER(?)
                    )
                      AND (
                        ? = 0
                        OR status IN (SELECT value FROM json_each(?))
                    )
                    ORDER BY created_at DESC, id DESC
                    """,
                    (
                        product_text,
                        product_text,
                        "%" + product_text + "%",
                        len(statuses),
                        statuses_json,
                    ),
                )
            ]
        for row in rows:
            meta = load_request_metadata(
                row["request_id"],
                database_path=self.db.database_path,
            )
            row["laserscribe"] = meta["laserscribe"]
            row["extra_fields"] = meta["extraFields"]
            row["extra_field_labels"] = meta["fieldLabels"]
            row["template_profile"] = meta["templateProfile"]
        return rows

    def get(self, rid):
        with self.db.connect() as c:
            r = c.execute(
                "SELECT * FROM requests WHERE request_id=?",
                (rid,),
            ).fetchone()
            if not r:
                return None
            o = dict(r)
            o["items"] = [
                dict(x)
                for x in c.execute(
                    "SELECT * FROM request_items WHERE request_id=? ORDER BY id",
                    (rid,),
                )
            ]
            o["submissions"] = [
                dict(x)
                for x in c.execute(
                    "SELECT * FROM submissions WHERE request_id=? ORDER BY version DESC",
                    (rid,),
                )
            ]
            o["timeline"] = [
                dict(x)
                for x in c.execute(
                    "SELECT id,old_status,new_status,changed_by,changed_at,note "
                    "FROM history WHERE request_id=? ORDER BY changed_at,id",
                    (rid,),
                )
            ]
            meta = load_request_metadata(rid, database_path=self.db.database_path)
            sub_matches = meta.get("submissionTemplates") or {}
            for sub in o["submissions"]:
                match_info = sub_matches.get(sub.get("submission_id"))
                sub["matched_template"] = dict(match_info) if isinstance(match_info, dict) else None
            o["laserscribe"] = meta["laserscribe"]
            o["extra_fields"] = meta["extraFields"]
            o["extra_field_labels"] = meta["fieldLabels"]
            o["template_profile"] = meta["templateProfile"]
            o["process_note"] = meta["processNote"]
            o["process_notes"] = normalize_process_notes(
                meta.get("processNotes"),
                legacy_process_note=meta.get("processNote") or "",
                fallback_author=o.get("created_by") or "",
                fallback_created_at=o.get("created_at") or "",
            )
            o["operator_note"] = meta["operatorNote"]
            o["previous_file_comments"] = extract_commented_removed_submissions(
                o["submissions"],
                submission_comments=meta.get("submissionComments"),
            )
            group_id = o.get("request_group_id")
            o["request_group"] = None
            if group_id:
                group = c.execute(
                    "SELECT * FROM request_groups WHERE group_id=?",
                    (group_id,),
                ).fetchone()
                if group:
                    group_data = dict(group)
                    group_meta = load_group_metadata(
                        group_id,
                        database_path=self.db.database_path,
                    )
                    group_data["laserscribe"] = group_meta["laserscribe"]
                    group_data["extra_fields"] = group_meta["extraFields"]
                    group_data["extra_field_labels"] = group_meta["fieldLabels"]
                    group_data["processes"] = []
                    for process in c.execute(
                        """
                        SELECT process_order, process_code, process_name,
                               request_id, items_json, requires_excel
                        FROM request_group_processes
                        WHERE group_id=?
                        ORDER BY process_order
                        """,
                        (group_id,),
                    ).fetchall():
                        process_data = dict(process)
                        process_data["items"] = json.loads(
                            process_data.pop("items_json")
                        )
                        proc_req_id = process_data.get("request_id")
                        proc_meta = (
                            load_request_metadata(
                                proc_req_id,
                                database_path=self.db.database_path,
                            )
                            if proc_req_id
                            else {"templateProfile": ""}
                        )
                        process_data["template_profile"] = (
                            proc_meta["templateProfile"]
                            or group_meta["processProfiles"].get(
                                process_data.get("process_code", ""),
                                "",
                            )
                        )
                        group_data["processes"].append(process_data)
                    o["request_group"] = group_data
            return o
    def status(
        self,
        rid,
        new_status,
        user,
        note="",
        expected_status=None,
    ):
        now = datetime.now().isoformat(
            timespec="seconds"
        )

        with self.db.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            request_row = connection.execute(
                """
                SELECT status
                FROM requests
                WHERE request_id = ?
                """,
                (rid,),
            ).fetchone()

            if request_row is None:
                return None

            old_status = request_row["status"]
            if (
                expected_status is not None
                and old_status != expected_status
            ):
                raise RequestConflictError(
                    "This Request was updated by someone else. "
                    "Refresh it before trying again."
                )

            cursor = connection.execute(
                """
                UPDATE requests
                SET
                    status = ?,
                    reviewed_by = ?,
                    reviewed_at = ?,
                    review_note = ?
                WHERE request_id = ?
                  AND status = ?
                """,
                (
                    new_status,
                    user,
                    now,
                    note,
                    rid,
                    old_status,
                ),
            )
            if cursor.rowcount != 1:
                raise RequestConflictError(
                    "This Request was updated by someone else. "
                    "Refresh it before trying again."
                )

            connection.execute(
                """
                INSERT INTO history
                (
                    request_id,
                    old_status,
                    new_status,
                    changed_by,
                    changed_at,
                    note
                )
                VALUES
                (
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    rid,
                    old_status,
                    new_status,
                    user,
                    now,
                    note,
                ),
            )
            connection.commit()

        return self.get(rid)
