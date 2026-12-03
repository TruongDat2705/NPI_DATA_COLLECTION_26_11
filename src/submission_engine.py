import base64
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
import uuid

from openpyxl.utils import get_column_letter

from src.excel_safety import safe_load_workbook, validate_ooxml_archive


def legacy_submission_tail(stored_path):
    """Extract the relative tail after `storage/submissions` for legacy absolute paths."""
    if not stored_path:
        return None
    parts = PureWindowsPath(str(stored_path)).parts
    for index in range(len(parts) - 2, -1, -1):
        if (
            parts[index].lower() == "storage"
            and parts[index + 1].lower() == "submissions"
        ):
            tail_parts = parts[index + 2:]
            if not tail_parts or any(
                part in ("", ".", "..") or "/" in part or "\\" in part or ":" in part
                for part in tail_parts
            ):
                return None
            return Path(*tail_parts)
    return None


class SubmissionEngine:
    def __init__(self, db, storage):
        self.db = db
        self.storage = Path(storage)
        self.storage.mkdir(parents=True, exist_ok=True)

    def _resolve_stored_path(self, stored_path):
        from app.security import resolve_path_within

        if not stored_path:
            raise FileNotFoundError("Submission file path is missing.")
        raw_path = str(stored_path)
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = self.storage / candidate
        try:
            return resolve_path_within(self.storage, candidate)
        except ValueError as error:
            if candidate.is_absolute() or PureWindowsPath(raw_path).is_absolute():
                tail = legacy_submission_tail(raw_path)
                if tail is not None:
                    try:
                        return resolve_path_within(self.storage, self.storage / tail)
                    except ValueError:
                        pass
            raise FileNotFoundError("Submission file is outside allowed storage.") from error

    def upload(self, rid, name, data, user):
        from app.security import resolve_path_within

        safe_name = Path(str(name or "")).name.strip()
        ext = Path(safe_name).suffix.lower()
        if not safe_name or ext not in (".xlsx", ".xlsm"):
            raise ValueError("Only .xlsx and .xlsm files are supported.")
        if (
            not rid
            or "/" in str(rid)
            or "\\" in str(rid)
            or ".." in Path(str(rid)).parts
        ):
            raise ValueError("Invalid request identifier.")
        if isinstance(data, (bytes, bytearray)):
            file_bytes = bytes(data)
        else:
            encoded = str(data).split(",")[-1]
            file_bytes = base64.b64decode(encoded, validate=True)
        validate_ooxml_archive(file_bytes, allow_macros=(ext == ".xlsm"))
        sid = "SUB-" + uuid.uuid4().hex[:8].upper()
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            request_row = c.execute(
                "SELECT status FROM requests WHERE request_id=?",
                (rid,),
            ).fetchone()
            if not request_row:
                raise ValueError("Request was not found.")
            if request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
                raise ValueError(
                    "A file can only be uploaded before submission or after rejection."
                )
            v = c.execute(
                "SELECT COALESCE(MAX(version),0)+1 v FROM submissions WHERE request_id=?",
                (rid,),
            ).fetchone()["v"]
            folder = resolve_path_within(
                self.storage,
                self.storage / str(rid) / f"version_{v:03d}",
            )
            folder.mkdir(parents=True, exist_ok=True)
            path = resolve_path_within(folder, folder / ("original" + ext))
            path.write_bytes(file_bytes)
            relative_stored_path = path.relative_to(self.storage.resolve()).as_posix()
            c.execute(
                "INSERT INTO submissions("
                "submission_id,request_id,version,original_name,"
                "stored_path,uploaded_by,uploaded_at,status"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (sid, rid, v, safe_name, relative_stored_path, user, now, "UPLOADED"),
            )
            c.execute(
                "INSERT INTO history("
                "request_id,old_status,new_status,changed_by,changed_at,note"
                ") VALUES(?,?,?,?,?,?)",
                (
                    rid,
                    request_row["status"],
                    request_row["status"],
                    user,
                    now,
                    f"Uploaded {safe_name} (version {v}).",
                ),
            )
        return {"submissionId": sid, "version": v, "fileName": safe_name}

    def submit(self, sid, user):
        results = self.submit_many([sid], user)
        return results[0] if results else None

    def _submit_many_in_connection(self, c, submission_ids, user):
        now = datetime.now().isoformat(timespec="seconds")
        validated = []
        for sid in submission_ids:
            s = c.execute(
                "SELECT * FROM submissions WHERE submission_id=?",
                (sid,),
            ).fetchone()
            if not s:
                return None
            request_row = c.execute(
                "SELECT status FROM requests WHERE request_id=?",
                (s["request_id"],),
            ).fetchone()
            if not request_row:
                return None
            latest = c.execute(
                "SELECT submission_id,status FROM submissions "
                "WHERE request_id=? ORDER BY version DESC LIMIT 1",
                (s["request_id"],),
            ).fetchone()
            if request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
                raise ValueError(
                    "This request is no longer accepting submissions."
                )
            if (
                s["status"] != "UPLOADED"
                or latest["submission_id"] != sid
                or latest["status"] != "UPLOADED"
            ):
                raise ValueError(
                    "Only the latest uploaded version can be submitted."
                )
            validated.append((sid, s["request_id"], request_row["status"]))

        results = []
        for sid, request_id, old_status in validated:
            submission_update = c.execute(
                "UPDATE submissions SET status=?,submitted_at=? "
                "WHERE submission_id=? AND status=?",
                ("SUBMITTED", now, sid, "UPLOADED"),
            )
            request_update = c.execute(
                "UPDATE requests SET status=? "
                "WHERE request_id=? AND status=?",
                ("PENDING_REVIEW", request_id, old_status),
            )
            if (
                submission_update.rowcount != 1
                or request_update.rowcount != 1
            ):
                raise ValueError(
                    "This request changed while it was being submitted. "
                    "Refresh and try again."
                )
            c.execute(
                "INSERT INTO history("
                "request_id,old_status,new_status,changed_by,changed_at,note"
                ") VALUES(?,?,?,?,?,?)",
                (
                    request_id,
                    old_status,
                    "PENDING_REVIEW",
                    user,
                    now,
                    "Excel file submitted for Owner review.",
                ),
            )
            results.append(
                {"status": "PENDING_REVIEW", "requestId": request_id}
            )
        return results

    def submit_many(self, submission_ids, user, connection=None):
        if connection is not None:
            return self._submit_many_in_connection(connection, submission_ids, user)
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self._submit_many_in_connection(c, submission_ids, user)

    def get(self, sid):
        with self.db.connect() as c:
            row = c.execute(
                "SELECT * FROM submissions WHERE submission_id=?",
                (sid,),
            ).fetchone()
            return dict(row) if row else None

    def preview(self, sid, sheet=None, start=1, end=200):
        submission = self.get(sid)
        if not submission:
            return None
        stored_path = self._resolve_stored_path(submission["stored_path"])
        if not stored_path.is_file():
            raise FileNotFoundError("Submission file was not found.")
        # shortcut: shows Excel cached values; formulas never recalculated by Excel show blank
        wb = safe_load_workbook(
            stored_path,
            data_only=True,
            read_only=False,
            keep_vba=stored_path.suffix.lower() == ".xlsm",
        )
        try:
            names = [
                name for name in wb.sheetnames if not name.startswith("_")
            ]
            if not names:
                names = wb.sheetnames
            ws = wb[sheet] if sheet in names else wb[names[0]]
            images = []
            for index, image in enumerate(ws._images):
                position = getattr(image.anchor, "_from", None)
                images.append({
                    "index": index,
                    "row": position.row + 1 if position else None,
                    "column": position.col + 1 if position else None,
                    "width": image.width,
                    "height": image.height,
                })
            image_rows = [
                image["row"] for image in images if image["row"] is not None
            ]
            image_columns = [
                image["column"]
                for image in images
                if image["column"] is not None and image["column"] <= 100
            ]
            max_row = max(ws.max_row, max(image_rows, default=1))
            max_column = min(
                max(ws.max_column, max(image_columns, default=1)),
                100,
            )
            end = min(
                max(end, max(image_rows, default=start)),
                start + 499,
                max_row,
            )
            cells = [
                [self.value(cell.value) for cell in row]
                for row in ws.iter_rows(
                    min_row=start,
                    max_row=end,
                    max_col=max_column,
                )
            ]
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "sheets": names,
                "sheetName": ws.title,
                "startRow": start,
                "endRow": end,
                "maxRow": max_row,
                "maxColumn": max_column,
                "columnLabels": [
                    get_column_letter(i) for i in range(1, max_column + 1)
                ],
                "rows": cells,
                "mergedRanges": [str(x) for x in ws.merged_cells.ranges],
                "images": images,
            }
        finally:
            wb.close()

    def preview_image(self, sid, sheet, image_index):
        submission = self.get(sid)
        if not submission:
            return None
        path = self._resolve_stored_path(submission["stored_path"])
        if not path.is_file():
            raise FileNotFoundError("Submission file was not found.")
        wb = safe_load_workbook(
            path,
            data_only=False,
            read_only=False,
            keep_vba=path.suffix.lower() == ".xlsm",
        )
        try:
            if sheet not in wb.sheetnames or sheet.startswith("_"):
                raise KeyError("Worksheet was not found.")
            images = wb[sheet]._images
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
            wb.close()

    @staticmethod
    def value(v):
        if isinstance(v, (datetime, date)):
            return v.isoformat()
        if v is None:
            return ""
        return v
