import base64
import csv
from datetime import date, datetime
import io
from pathlib import Path, PureWindowsPath
import uuid

from openpyxl.utils import get_column_letter

from src.excel_safety import safe_load_workbook, validate_ooxml_archive


EXCEL_SUBMISSION_EXTENSIONS = {".xlsx", ".xlsm"}
IMAGE_SUBMISSION_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
PDF_SUBMISSION_EXTENSIONS = {".pdf"}
INLINE_PREVIEW_MIME_TYPES = {
    **IMAGE_SUBMISSION_MIME_TYPES,
    ".pdf": "application/pdf",
}
TEXT_SUBMISSION_EXTENSIONS = {".csv", ".txt"}
OFFICE_DOWNLOAD_EXTENSIONS = {".xls", ".doc", ".docx", ".ppt", ".pptx"}
ALLOWED_SUBMISSION_EXTENSIONS = (
    EXCEL_SUBMISSION_EXTENSIONS
    | set(IMAGE_SUBMISSION_MIME_TYPES)
    | PDF_SUBMISSION_EXTENSIONS
    | TEXT_SUBMISSION_EXTENSIONS
    | OFFICE_DOWNLOAD_EXTENSIONS
)
MAX_TEXT_PREVIEW_BYTES = 200 * 1024
MAX_CSV_PREVIEW_ROWS = 200
MAX_CSV_PREVIEW_COLS = 50
MAX_TEXT_PREVIEW_LINES = 500
OLE2_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def is_excel_submission_extension(extension):
    """Return True when the file extension supports Excel analysis."""
    return str(extension or "").strip().lower() in EXCEL_SUBMISSION_EXTENSIONS


def validate_submission_file(file_name, file_bytes):
    """Validate submission filename extension and magic-byte/archive content."""
    safe_name = Path(str(file_name or "")).name.strip()
    ext = Path(safe_name).suffix.lower()
    if not safe_name or ext not in ALLOWED_SUBMISSION_EXTENSIONS:
        raise ValueError(
            "Unsupported file type. Allowed formats: .xlsx, .xlsm, .xls, "
            ".csv, .txt, .pdf, .png, .jpg, .jpeg, .gif, .webp, .bmp, "
            ".doc, .docx, .ppt, .pptx."
        )
    if not file_bytes:
        raise ValueError("The uploaded file is empty.")

    if ext in EXCEL_SUBMISSION_EXTENSIONS:
        validate_ooxml_archive(file_bytes, allow_macros=(ext == ".xlsm"))
    elif ext in {".docx", ".pptx"}:
        validate_ooxml_archive(file_bytes, allow_macros=False)
    elif ext == ".png" and not file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG image content.")
    elif ext in {".jpg", ".jpeg"} and not file_bytes.startswith(b"\xff\xd8\xff"):
        raise ValueError("Invalid JPEG image content.")
    elif ext == ".gif" and not file_bytes.startswith((b"GIF87a", b"GIF89a")):
        raise ValueError("Invalid GIF image content.")
    elif ext == ".webp" and not (
        len(file_bytes) >= 12 and file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP"
    ):
        raise ValueError("Invalid WebP image content.")
    elif ext == ".bmp" and not file_bytes.startswith(b"BM"):
        raise ValueError("Invalid BMP image content.")
    elif ext == ".pdf":
        header = file_bytes[:1024].lstrip(b"\xef\xbb\xbf \t\r\n")
        if not header.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF document content.")
    elif ext in {".xls", ".doc", ".ppt"} and not file_bytes.startswith(OLE2_HEADER):
        raise ValueError(f"Invalid {ext} document content.")
    elif ext in TEXT_SUBMISSION_EXTENSIONS and b"\x00" in file_bytes[:8192]:
        raise ValueError(f"Invalid {ext} text content.")

    return safe_name, ext


def _read_text_snippet(stored_path):
    with stored_path.open("rb") as handle:
        raw = handle.read(MAX_TEXT_PREVIEW_BYTES + 1)
    truncated = len(raw) > MAX_TEXT_PREVIEW_BYTES
    snippet = raw[:MAX_TEXT_PREVIEW_BYTES]
    try:
        return snippet.decode("utf-8-sig"), truncated
    except UnicodeDecodeError:
        return snippet.decode("latin-1", errors="replace"), truncated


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

    def upload(self, rid, name, data, user, initial_status="UPLOADED", submitted_at=None):
        from app.security import resolve_path_within

        if initial_status not in ("UPLOADED", "SUBMITTED"):
            raise ValueError("Invalid submission status.")
        if isinstance(data, (bytes, bytearray)):
            file_bytes = bytes(data)
        else:
            encoded = str(data).split(",")[-1]
            file_bytes = base64.b64decode(encoded, validate=True)
        safe_name, ext = validate_submission_file(name, file_bytes)
        if (
            not rid
            or "/" in str(rid)
            or "\\" in str(rid)
            or ".." in Path(str(rid)).parts
        ):
            raise ValueError("Invalid request identifier.")
        sid = "SUB-" + uuid.uuid4().hex[:8].upper()
        now = datetime.now().isoformat(timespec="seconds")
        sub_at = (submitted_at or now) if initial_status == "SUBMITTED" else None
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            request_row = c.execute(
                "SELECT status FROM requests WHERE request_id=?",
                (rid,),
            ).fetchone()
            if not request_row:
                raise ValueError("Request was not found.")
            if initial_status == "UPLOADED" and request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
                raise ValueError(
                    "A file can only be uploaded before submission or after rejection."
                )
            if initial_status == "SUBMITTED" and request_row["status"] != "PENDING_REVIEW":
                raise ValueError(
                    "Files can no longer be uploaded after approval or cancellation."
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
                "stored_path,uploaded_by,uploaded_at,submitted_at,status"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                (sid, rid, v, safe_name, relative_stored_path, user, now, sub_at, initial_status),
            )
            action_verb = "Added submitted file" if initial_status == "SUBMITTED" else "Uploaded"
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
                    f"{action_verb} {safe_name} (version {v}).",
                ),
            )
        return {"submissionId": sid, "version": v, "fileName": safe_name, "status": initial_status, "uploadedAt": now}

    def replace_submission(
        self,
        rid,
        old_sid,
        name,
        data,
        user,
        initial_status="UPLOADED",
        submitted_at=None,
    ):
        from app.security import resolve_path_within

        if initial_status not in ("UPLOADED", "SUBMITTED"):
            raise ValueError("Invalid submission status.")
        if isinstance(data, (bytes, bytearray)):
            file_bytes = bytes(data)
        else:
            encoded = str(data).split(",")[-1]
            file_bytes = base64.b64decode(encoded, validate=True)
        safe_name, ext = validate_submission_file(name, file_bytes)
        if (
            not rid
            or "/" in str(rid)
            or "\\" in str(rid)
            or ".." in Path(str(rid)).parts
        ):
            raise ValueError("Invalid request identifier.")
        sid = "SUB-" + uuid.uuid4().hex[:8].upper()
        now = datetime.now().isoformat(timespec="seconds")
        sub_at = (submitted_at or now) if initial_status == "SUBMITTED" else None
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT * FROM submissions WHERE submission_id=? AND request_id=?",
                (old_sid, rid),
            ).fetchone()
            if not old:
                raise LookupError("Submission to replace was not found.")
            if old["status"] not in ("UPLOADED", "SUBMITTED"):
                raise ValueError("Only active files can be replaced.")
            request_row = c.execute(
                "SELECT status FROM requests WHERE request_id=?",
                (rid,),
            ).fetchone()
            if not request_row or (
                (initial_status == "UPLOADED" and request_row["status"] not in ("PENDING_REQUEST", "REJECTED"))
                or (initial_status == "SUBMITTED" and request_row["status"] != "PENDING_REVIEW")
            ):
                raise ValueError("Files can no longer be edited on this request.")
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
                "stored_path,uploaded_by,uploaded_at,submitted_at,status"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                (sid, rid, v, safe_name, relative_stored_path, user, now, sub_at, initial_status),
            )
            updated = c.execute(
                "UPDATE submissions SET status='REMOVED' "
                "WHERE submission_id=? AND status IN ('UPLOADED', 'SUBMITTED')",
                (old_sid,),
            )
            if updated.rowcount != 1:
                raise ValueError("Submission changed concurrently; refresh and try again.")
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
                    f"Replaced {old['original_name']} ({old_sid}) with {safe_name} (version {v}).",
                ),
            )
        return {
            "submissionId": sid,
            "replacedSubmissionId": old_sid,
            "version": v,
            "fileName": safe_name,
            "status": initial_status,
            "uploadedAt": now,
        }

    def remove_uploaded_submission(self, sid, user):
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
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
            if not request_row or request_row["status"] not in ("PENDING_REQUEST", "REJECTED", "PENDING_REVIEW"):
                raise ValueError(
                    "Files can no longer be removed after approval or cancellation."
                )
            if s["status"] not in ("UPLOADED", "SUBMITTED"):
                raise ValueError("Only active uploaded or submitted files can be removed.")
            removed_verb = "Removed submitted file" if s["status"] == "SUBMITTED" else "Removed pending file"
            updated = c.execute(
                "UPDATE submissions SET status='REMOVED' "
                "WHERE submission_id=? AND status IN ('UPLOADED', 'SUBMITTED')",
                (sid,),
            )
            if updated.rowcount != 1:
                raise ValueError("Submission changed concurrently; refresh and try again.")
            c.execute(
                "INSERT INTO history(request_id,old_status,new_status,changed_by,changed_at,note) VALUES(?,?,?,?,?,?)",
                (
                    s["request_id"],
                    request_row["status"],
                    request_row["status"],
                    user,
                    now,
                    f"{removed_verb} {s['original_name']} ({sid}).",
                ),
            )
        return dict(s)

    def submit(self, sid, user):
        results = self.submit_many([sid], user)
        return results[0] if results else None

    def _submit_many_in_connection(
        self,
        c,
        submission_ids,
        user,
        allowed_submission_ids_by_request=None,
    ):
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
            if request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
                raise ValueError(
                    "This request is no longer accepting submissions."
                )
            allowed_for_req = (
                allowed_submission_ids_by_request.get(s["request_id"])
                if allowed_submission_ids_by_request is not None
                else None
            )
            if allowed_for_req is not None:
                if s["status"] != "UPLOADED" or sid not in allowed_for_req:
                    raise ValueError(
                        "Only active uploaded files can be submitted."
                    )
            else:
                latest = c.execute(
                    "SELECT submission_id,status FROM submissions "
                    "WHERE request_id=? ORDER BY version DESC LIMIT 1",
                    (s["request_id"],),
                ).fetchone()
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
        updated_requests = set()
        for sid, request_id, old_status in validated:
            submission_update = c.execute(
                "UPDATE submissions SET status=?,submitted_at=? "
                "WHERE submission_id=? AND status=?",
                ("SUBMITTED", now, sid, "UPLOADED"),
            )
            if submission_update.rowcount != 1:
                raise ValueError(
                    "This request changed while it was being submitted. "
                    "Refresh and try again."
                )
            if request_id not in updated_requests:
                request_update = c.execute(
                    "UPDATE requests SET status=? "
                    "WHERE request_id=? AND status=?",
                    ("PENDING_REVIEW", request_id, old_status),
                )
                if request_update.rowcount != 1:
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
                        "Submission files submitted for Owner review.",
                    ),
                )
                updated_requests.add(request_id)
                results.append(
                    {"status": "PENDING_REVIEW", "requestId": request_id}
                )
        return results

    def submit_many(
        self,
        submission_ids,
        user,
        connection=None,
        allowed_submission_ids_by_request=None,
    ):
        if connection is not None:
            return self._submit_many_in_connection(
                connection,
                submission_ids,
                user,
                allowed_submission_ids_by_request=allowed_submission_ids_by_request,
            )
        with self.db.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self._submit_many_in_connection(
                c,
                submission_ids,
                user,
                allowed_submission_ids_by_request=allowed_submission_ids_by_request,
            )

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
        read_only_archive = submission.get("status") == "REMOVED"
        stored_path = self._resolve_stored_path(submission["stored_path"])
        if not stored_path.is_file():
            raise FileNotFoundError("Submission file was not found.")
        ext = stored_path.suffix.lower()
        file_size = stored_path.stat().st_size
        if ext in IMAGE_SUBMISSION_MIME_TYPES:
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "previewType": "image",
                "analysisSupported": False,
                "readOnlyArchive": read_only_archive,
                "mimeType": IMAGE_SUBMISSION_MIME_TYPES[ext],
                "fileSize": file_size,
                "inlineUrl": f"/api/submissions/{sid}/preview/file",
            }
        if ext in PDF_SUBMISSION_EXTENSIONS:
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "previewType": "pdf",
                "analysisSupported": False,
                "readOnlyArchive": read_only_archive,
                "mimeType": "application/pdf",
                "fileSize": file_size,
                "inlineUrl": f"/api/submissions/{sid}/preview/file",
            }
        if ext == ".csv":
            text, bytes_truncated = _read_text_snippet(stored_path)
            parsed_rows = []
            truncated = bytes_truncated
            reader = csv.reader(io.StringIO(text))
            for row_index, row in enumerate(reader):
                if row_index >= MAX_CSV_PREVIEW_ROWS:
                    truncated = True
                    break
                if len(row) > MAX_CSV_PREVIEW_COLS:
                    truncated = True
                parsed_rows.append(row[:MAX_CSV_PREVIEW_COLS])
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "previewType": "csv",
                "analysisSupported": False,
                "readOnlyArchive": read_only_archive,
                "fileSize": file_size,
                "rows": parsed_rows,
                "truncated": truncated,
            }
        if ext == ".txt":
            text, bytes_truncated = _read_text_snippet(stored_path)
            lines = text.splitlines()
            truncated = bytes_truncated or len(lines) > MAX_TEXT_PREVIEW_LINES
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "previewType": "text",
                "analysisSupported": False,
                "readOnlyArchive": read_only_archive,
                "fileSize": file_size,
                "text": "\n".join(lines[:MAX_TEXT_PREVIEW_LINES]),
                "truncated": truncated,
            }
        if not is_excel_submission_extension(ext):
            return {
                "submissionId": sid,
                "fileName": submission["original_name"],
                "previewType": "download_only",
                "analysisSupported": False,
                "readOnlyArchive": read_only_archive,
                "fileSize": file_size,
                "message": "Preview is not supported for this file format. Download the original file to view it.",
            }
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
                "previewType": "excel",
                "analysisSupported": True,
                "readOnlyArchive": read_only_archive,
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
        if not is_excel_submission_extension(path.suffix):
            raise ValueError("Embedded worksheet images are only available for Excel files.")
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
