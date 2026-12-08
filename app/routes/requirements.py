from datetime import datetime, timezone
import hashlib
import json
import mimetypes
import os
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import quote

from flask import (
    Blueprint,
    current_app,
    jsonify,
    request,
    send_file,
)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from app.decorators import require_role
from app.routes import requests as request_routes
from app.security import resolve_path_within, sanitize_download_name
from src.activity import record_audit, utc_now_text
from src.database import get_application_root
import src.requirement_file_manager as requirement_file_manager
from src.process_group_engine import (
    AVAILABLE_EXTRA_FIELDS,
    AVAILABLE_TEMPLATE_PROFILES,
    assign_process_to_group,
    list_known_processes,
    load_process_groups,
    resolve_group_for_process,
    save_process_groups,
)
from src.requirement_engine import (
    RequirementEngine,
)
from src.requirement_file_manager import (
    ACTIVE_FILE_PATH,
    PRODUCT_ACTIVE_DIRECTORY,
    add_process_to_product,
    add_product_to_catalog,
    delete_process_from_product,
    product_requirement_paths,
    read_product_catalog,
    update_process_in_product,
)
requirement_blueprint = Blueprint(
    "requirement",
    __name__,
)
PROJECT_ROOT = get_application_root()
PROCESS_DOCUMENT_DIRECTORY = PROJECT_ROOT / "storage" / "process_documents"
_PROCESS_DOCUMENT_LOCK = threading.Lock()
_DOCUMENT_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def _process_document_directory(product_code, process_code):
    # Compact 24-hex hash avoids Windows MAX_PATH failures from nested 64-char folders.
    key = hashlib.sha256(
        f"{product_code}\0{process_code}".encode("utf-8")
    ).hexdigest()[:24]
    return PROCESS_DOCUMENT_DIRECTORY / key


def _legacy_process_document_directory(product_code, process_code):
    product_key = hashlib.sha256(
        product_code.encode("utf-8")
    ).hexdigest()
    process_key = hashlib.sha256(
        process_code.encode("utf-8")
    ).hexdigest()
    return PROCESS_DOCUMENT_DIRECTORY / product_key / process_key


def _write_process_documents_metadata(directory, documents):
    temporary_metadata_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".m-",
            suffix=".tmp",
            delete=False,
        ) as metadata_file:
            temporary_metadata_path = Path(metadata_file.name)
            json.dump({"documents": documents}, metadata_file)
        os.replace(temporary_metadata_path, directory / "meta.json")
    except OSError:
        if temporary_metadata_path and temporary_metadata_path.exists():
            temporary_metadata_path.unlink()
        raise


def _migrate_legacy_process_document(product_code, process_code, directory):
    if (directory / "meta.json").is_file():
        return
    try:
        legacy_dir = _legacy_process_document_directory(
            product_code,
            process_code,
        )
        legacy_meta_path = legacy_dir / "metadata.json"
        if not legacy_meta_path.is_file():
            return
        legacy_meta = json.loads(legacy_meta_path.read_text(encoding="utf-8"))
        if not isinstance(legacy_meta, dict):
            return
        stored_name = legacy_meta.get("storedName", "")
        file_name = legacy_meta.get("fileName")
        if (
            stored_name != "process-document"
            or not isinstance(file_name, str)
            or not file_name
            or secure_filename(file_name) != file_name
        ):
            return
        legacy_file = legacy_dir / stored_name
        if not legacy_file.is_file():
            return
        directory.mkdir(parents=True, exist_ok=True)
        doc_id = uuid.uuid4().hex[:12]
        target_name = f"{doc_id}.bin"
        target_path = directory / target_name
        shutil.copy2(legacy_file, target_path)
        file_stat = target_path.stat()
        entry = {
            "documentId": doc_id,
            "fileName": file_name,
            "storedName": target_name,
            "fileSize": file_stat.st_size,
            "uploadedBy": "",
            "uploadedAtUtc": datetime.fromtimestamp(
                file_stat.st_mtime,
                timezone.utc,
            ).isoformat(),
        }
        _write_process_documents_metadata(directory, [entry])
    except (OSError, ValueError, TypeError):
        return
    for stale_path in (legacy_meta_path, legacy_file):
        try:
            stale_path.unlink(missing_ok=True)
        except OSError:
            pass


def _read_documents_unlocked(product_code, process_code):
    directory = _process_document_directory(product_code, process_code)
    _migrate_legacy_process_document(product_code, process_code, directory)
    metadata_path = directory / "meta.json"
    if not metadata_path.is_file():
        return directory, []
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return directory, []
    raw_documents = (
        metadata.get("documents", [])
        if isinstance(metadata, dict)
        else []
    )
    if not isinstance(raw_documents, list):
        return directory, []
    valid_documents = []
    for item in raw_documents:
        if not isinstance(item, dict):
            continue
        doc_id = item.get("documentId", "")
        stored_name = item.get("storedName", "")
        file_name = item.get("fileName")
        if (
            not isinstance(doc_id, str)
            or not _DOCUMENT_ID_RE.fullmatch(doc_id)
            or stored_name != f"{doc_id}.bin"
            or not isinstance(file_name, str)
            or not file_name
            or secure_filename(file_name) != file_name
        ):
            continue
        try:
            document_path = resolve_path_within(directory, directory / stored_name)
        except ValueError:
            continue
        if not document_path.is_file():
            continue
        file_size = item.get("fileSize")
        if not isinstance(file_size, int) or file_size < 0:
            try:
                file_size = document_path.stat().st_size
            except OSError:
                continue
        valid_documents.append({
            "documentId": doc_id,
            "fileName": file_name,
            "storedName": stored_name,
            "fileSize": file_size,
            "uploadedBy": str(item.get("uploadedBy") or ""),
            "uploadedAtUtc": str(item.get("uploadedAtUtc") or ""),
        })
    return directory, valid_documents


def _read_process_documents(product_code, process_code):
    with _PROCESS_DOCUMENT_LOCK:
        return _read_documents_unlocked(product_code, process_code)


def _serialize_process_document(product_code, process_code, entry):
    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    doc_id = entry["documentId"]
    return {
        "documentId": doc_id,
        "fileName": entry["fileName"],
        "fileSize": entry["fileSize"],
        "uploadedBy": entry.get("uploadedBy") or "",
        "uploadedAtUtc": entry.get("uploadedAtUtc") or "",
        "downloadUrl": (
            f"/api/process-documents/{encoded_product}/"
            f"{encoded_process}/{doc_id}/download"
        ),
    }


def _send_process_document(directory, entry):
    try:
        document_path = resolve_path_within(
            directory,
            directory / entry["storedName"],
        )
    except ValueError:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested Process Document was not found.",
        }), 404
    if not document_path.is_file():
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested Process Document was not found.",
        }), 404
    response = send_file(
        document_path,
        as_attachment=True,
        download_name=sanitize_download_name(entry["fileName"], "document"),
        mimetype="application/octet-stream",
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "sandbox"
    response.headers["Cache-Control"] = "no-store"
    return response


@requirement_blueprint.get(
    "/api/process-documents/<string:product_code>/<string:process_code>"
)
@require_role("OWNER", "OPERATOR")
def process_document_information(product_code, process_code):
    _, documents = _read_process_documents(product_code, process_code)
    serialized = [
        _serialize_process_document(product_code, process_code, doc)
        for doc in documents
    ]
    return jsonify({
        "status": "COMPLETED",
        "available": bool(serialized),
        "count": len(serialized),
        "fileName": serialized[-1]["fileName"] if serialized else None,
        "documents": serialized,
    }), 200


@requirement_blueprint.post(
    "/api/process-documents/<string:product_code>/<string:process_code>"
)
@require_role("OWNER")
def upload_process_document(product_code, process_code):
    uploaded_file = request.files.get("file")
    original_name = secure_filename(uploaded_file.filename or "") if uploaded_file else ""
    if not original_name:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Choose a file to upload.",
        }), 400

    directory = _process_document_directory(product_code, process_code)
    doc_id = uuid.uuid4().hex[:12]
    stored_name = f"{doc_id}.bin"
    document_path = directory / stored_name

    temporary_path = None
    metadata_written = False
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=directory,
            prefix=".d-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        uploaded_file.save(temporary_path)
        if temporary_path.stat().st_size <= 0:
            temporary_path.unlink(missing_ok=True)
            temporary_path = None
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "The uploaded Process Document is empty.",
            }), 400
        os.replace(temporary_path, document_path)
        temporary_path = None
        entry = {
            "documentId": doc_id,
            "fileName": original_name,
            "storedName": stored_name,
            "fileSize": document_path.stat().st_size,
            "uploadedBy": (
                getattr(current_user, "display_name", None)
                or getattr(current_user, "username", None)
                or ""
            ),
            "uploadedAtUtc": datetime.now(timezone.utc).isoformat(),
        }
        with _PROCESS_DOCUMENT_LOCK:
            _, existing = _read_documents_unlocked(product_code, process_code)
            updated = [*existing, entry]
            _write_process_documents_metadata(directory, updated)
            metadata_written = True
    except OSError:
        current_app.logger.exception("Unable to save Process Document.")
        if temporary_path and temporary_path.exists():
            temporary_path.unlink(missing_ok=True)
        if not metadata_written and document_path.exists():
            document_path.unlink(missing_ok=True)
        return jsonify({
            "status": "PROCESS_DOCUMENT_ERROR",
            "message": "Unable to save the Process Document.",
        }), 500

    serialized = [
        _serialize_process_document(product_code, process_code, doc)
        for doc in updated
    ]
    return jsonify({
        "status": "COMPLETED",
        "message": "Process Document uploaded successfully.",
        "fileName": original_name,
        "document": serialized[-1],
        "documents": serialized,
        "count": len(serialized),
    }), 201


@requirement_blueprint.get(
    "/api/process-documents/<string:product_code>/<string:process_code>/"
    "<string:document_id>/download"
)
@require_role("OWNER", "OPERATOR")
def download_specific_process_document(product_code, process_code, document_id):
    if not _DOCUMENT_ID_RE.fullmatch(document_id):
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested Process Document was not found.",
        }), 404
    directory, documents = _read_process_documents(product_code, process_code)
    entry = next(
        (doc for doc in documents if doc["documentId"] == document_id),
        None,
    )
    if entry is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested Process Document was not found.",
        }), 404
    return _send_process_document(directory, entry)


@requirement_blueprint.get(
    "/api/process-documents/<string:product_code>/<string:process_code>/download"
)
@require_role("OWNER", "OPERATOR")
def download_process_document(product_code, process_code):
    directory, documents = _read_process_documents(product_code, process_code)
    if not documents:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No Process Document is available for this process.",
        }), 404
    return _send_process_document(directory, documents[-1])


@requirement_blueprint.delete(
    "/api/process-documents/<string:product_code>/<string:process_code>/<string:document_id>"
)
@require_role("OWNER")
def delete_process_document(product_code, process_code, document_id):
    if not _DOCUMENT_ID_RE.fullmatch(document_id):
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested Process Document was not found.",
        }), 404
    with _PROCESS_DOCUMENT_LOCK:
        directory, documents = _read_documents_unlocked(product_code, process_code)
        target = next(
            (doc for doc in documents if doc["documentId"] == document_id),
            None,
        )
        if target is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The requested Process Document was not found.",
            }), 404
        remaining = [
            doc for doc in documents if doc["documentId"] != document_id
        ]
        try:
            _write_process_documents_metadata(directory, remaining)
        except OSError:
            current_app.logger.exception("Unable to delete Process Document.")
            return jsonify({
                "status": "PROCESS_DOCUMENT_ERROR",
                "message": "Unable to delete the Process Document.",
            }), 500
        try:
            target_path = resolve_path_within(
                directory,
                directory / target["storedName"],
            )
            target_path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
    serialized = [
        _serialize_process_document(product_code, process_code, doc)
        for doc in remaining
    ]
    return jsonify({
        "status": "COMPLETED",
        "message": "Process Document deleted.",
        "deletedDocumentId": document_id,
        "available": bool(serialized),
        "count": len(serialized),
        "fileName": serialized[-1]["fileName"] if serialized else None,
        "documents": serialized,
    }), 200


@requirement_blueprint.get(
    "/api/requirement/products"
)
@login_required
def search_requirement_products():
    query = request.args.get("q", "").strip().casefold()
    package_code = request.args.get("packageCode", "").strip().casefold()
    products = [
        {
            "productCode": item["productCode"],
            "productName": item.get("productName", ""),
            "packageCode": item.get("packageCode", ""),
        }
        for item in read_product_catalog()
        if item.get("status", "").casefold() == "active"
    ]
    if not products and PRODUCT_ACTIVE_DIRECTORY.exists():
        products = [
            {
                "productCode": path.stem,
                "productName": "",
                "packageCode": "",
            }
            for path in PRODUCT_ACTIVE_DIRECTORY.glob("*.xlsx")
            if path.is_file()
        ]
    products = sorted(
        products,
        key=lambda item: item["productCode"].casefold(),
    )

    if query:
        products.sort(
            key=lambda product: (
                not product["productCode"].casefold().startswith(query),
                product["productCode"].casefold().find(query),
                product["productCode"].casefold(),
            )
        )
        products = [
            product for product in products
            if (
                query in product["productCode"].casefold()
                or query in product["productName"].casefold()
            )
        ]
    if package_code:
        products = [
            product for product in products
            if product["packageCode"].casefold() == package_code
        ]

    return jsonify({
        "status": "COMPLETED",
        "products": products[:20],
    }), 200


@requirement_blueprint.get("/api/requirement/packages")
@login_required
def list_requirement_packages():
    packages = {}
    for product in read_product_catalog():
        if product.get("status", "").casefold() != "active":
            continue
        code = str(product.get("packageCode") or "").strip()
        if code:
            packages[code.casefold()] = {
                "packageCode": code,
                "packageName": str(product.get("packageName") or code).strip(),
            }
    return jsonify({
        "status": "COMPLETED",
        "packages": sorted(
            packages.values(),
            key=lambda item: item["packageCode"].casefold(),
        ),
    }), 200


def create_requirement_engine():
    """
    Create a fresh RequirementEngine using
    the currently active Excel library.

    A new engine is created for each search so
    a newly activated workbook can be used
    without restarting the Flask server.
    """

    if not ACTIVE_FILE_PATH.exists() or not ACTIVE_FILE_PATH.is_file():
        raise FileNotFoundError(
            "The active Data Requirement Excel file was not found."
        )

    return RequirementEngine(
        ACTIVE_FILE_PATH,
    )


def create_product_requirement_engine(product_code):
    active_file_path, _, _ = product_requirement_paths(
        product_code
    )
    if not active_file_path.exists() or not active_file_path.is_file():
        raise FileNotFoundError(
            "No active Data Requirement library exists "
            f"for product {product_code}."
        )
    return RequirementEngine(
        active_file_path,
        product_code=product_code,
    )


@requirement_blueprint.get(
    "/api/requirement"
)
@login_required
def search_requirement():
    query = request.args.get(
        "q",
        "",
    ).strip()
    product_code = request.args.get(
        "productCode",
        query,
    ).strip()

    if not query:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Package or Product is required."
            ),
        }), 400

    try:
        requirement_engine = create_product_requirement_engine(
            product_code
        )

        result = requirement_engine.search(
            query
        )
        if result.get("entityType") == "PRODUCT":
            catalog_product = next(
                (
                    item
                    for item in read_product_catalog()
                    if item.get("productCode", "").casefold()
                    == product_code.casefold()
                ),
                None,
            )
            if catalog_product:
                result["product"]["ProductName"] = (
                    catalog_product.get("productName")
                    or result["product"].get("ProductName")
                )
                result["product"]["PackageCode"] = (
                    catalog_product.get("packageCode", "")
                )
                result["package"] = {
                    "PackageCode": catalog_product.get(
                        "packageCode",
                        "",
                    ),
                    "PackageName": catalog_product.get(
                        "packageName",
                    )
                    or catalog_product.get("packageCode", ""),
                }
            group_config = load_process_groups()
            for process in result.get("processes") or []:
                proc_group = resolve_group_for_process(
                    process.get("ProcessCode"),
                    config=group_config,
                )
                process["ProcessGroup"] = {
                    "groupCode": proc_group["groupCode"],
                    "groupName": proc_group["groupName"],
                    "rules": proc_group.get("rules") or {},
                }
    except FileNotFoundError as error:
        return jsonify({
            "status": "CONFIGURATION_MISSING",
            "message": str(error),
        }), 503
    except ValueError as error:
        return jsonify({
            "status":
                "INVALID_REQUIREMENT_LIBRARY",

            "message": str(error),
        }), 422
    except Exception:
        current_app.logger.exception(
            "Unable to read Data Requirement library for %s.",
            product_code,
        )
        return jsonify({
            "status": "REQUIREMENT_ERROR",
            "message": (
                "Unable to read the active "
                "Data Requirement library."
            ),
        }), 500

    return jsonify(
        result
    ), 200


@requirement_blueprint.post("/api/requirements/products")
@require_role("OWNER", "ADMIN")
def create_catalog_product():
    payload = request.get_json(silent=True) or {}
    package_code = str(payload.get("packageCode") or "").strip()
    package_name = str(payload.get("packageName") or "").strip() or package_code
    product_code = str(payload.get("productCode") or "").strip()
    product_name = str(payload.get("productName") or "").strip() or product_code
    clone_from = str(payload.get("cloneFromProductCode") or "").strip() or None
    actor_name = (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "User"
    )
    try:
        created = add_product_to_catalog(
            package_code=package_code,
            product_code=product_code,
            product_name=product_name,
            added_by=actor_name,
            package_name=package_name,
            clone_from_product_code=clone_from,
        )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to add product to catalog.")
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to add the new Product.",
        }), 500

    with request_routes.database.connect() as connection:
        record_audit(
            connection,
            current_user.user_id,
            "CATALOG_PRODUCT_ADDED",
            "PRODUCT",
            created["productCode"],
            created,
            utc_now_text(),
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Product {created['productCode']} added successfully.",
        "product": created,
    }), 201


@requirement_blueprint.post("/api/requirements/products/<string:product_code>/processes")
@require_role("OWNER", "ADMIN")
def add_product_process_step(product_code):
    payload = request.get_json(silent=True) or {}
    process_code = str(payload.get("processCode") or "").strip()
    process_name = str(payload.get("processName") or "").strip()
    process_order = payload.get("processOrder")
    group_code = str(payload.get("groupCode") or "").strip().upper()
    items = payload.get("items")
    actor_name = (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "User"
    )
    try:
        if group_code and group_code != "DEFAULT":
            groups_cfg = load_process_groups().get("groups") or []
            if not any(g.get("groupCode") == group_code for g in groups_cfg):
                raise ValueError(f"Process Group '{group_code}' does not exist.")
        created = add_process_to_product(
            product_code=product_code,
            process_code=process_code,
            process_name=process_name,
            added_by=actor_name,
            process_order=process_order,
            items=items,
        )
        if group_code and group_code != "DEFAULT":
            assign_process_to_group(
                created["processCode"],
                group_code,
                updated_by=actor_name,
            )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to add process to product %s.", product_code)
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to add the new Process.",
        }), 500

    with request_routes.database.connect() as connection:
        record_audit(
            connection,
            current_user.user_id,
            "PRODUCT_PROCESS_ADDED",
            "PRODUCT",
            created["productCode"],
            {**created, "groupCode": group_code or "DEFAULT"},
            utc_now_text(),
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Process {created['processCode']} added to {created['productCode']}.",
        "process": created,
    }), 201


@requirement_blueprint.put("/api/requirements/products/<string:product_code>/processes/<string:process_code>")
@require_role("OWNER", "ADMIN")
def update_product_process_step(product_code, process_code):
    payload = request.get_json(silent=True) or {}
    process_name = payload.get("processName")
    process_order = payload.get("processOrder")
    actor_name = (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "User"
    )
    try:
        updated = update_process_in_product(
            product_code=product_code,
            process_code=process_code,
            process_name=process_name,
            process_order=process_order,
            updated_by=actor_name,
        )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to update process %s on product %s.", process_code, product_code)
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to update the Process.",
        }), 500

    with request_routes.database.connect() as connection:
        record_audit(
            connection,
            current_user.user_id,
            "PRODUCT_PROCESS_UPDATED",
            "PRODUCT",
            updated["productCode"],
            updated,
            utc_now_text(),
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Process {updated['processCode']} updated on {updated['productCode']}.",
        "process": updated,
    }), 200


@requirement_blueprint.delete("/api/requirements/products/<string:product_code>/processes/<string:process_code>")
@require_role("OWNER", "ADMIN")
def delete_product_process_step(product_code, process_code):
    actor_name = (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "User"
    )
    try:
        removed = delete_process_from_product(
            product_code=product_code,
            process_code=process_code,
            deleted_by=actor_name,
        )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to delete process %s on product %s.", process_code, product_code)
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to delete the Process.",
        }), 500

    with request_routes.database.connect() as connection:
        record_audit(
            connection,
            current_user.user_id,
            "PRODUCT_PROCESS_DELETED",
            "PRODUCT",
            removed["productCode"],
            removed,
            utc_now_text(),
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Process {removed['processCode']} removed from {removed['productCode']}.",
        "process": removed,
    }), 200


@requirement_blueprint.get("/api/process-groups")
@require_role("ADMIN", "OWNER", "OPERATOR")
def get_process_groups_route():
    config = load_process_groups()
    return jsonify({
        "status": "COMPLETED",
        "groups": config.get("groups") or [],
        "availableExtraFields": list(AVAILABLE_EXTRA_FIELDS),
        "availableTemplateProfiles": list(AVAILABLE_TEMPLATE_PROFILES),
        "knownProcesses": list_known_processes(requirement_file_manager.PRODUCT_ACTIVE_DIRECTORY),
        "updatedAtUtc": config.get("updatedAtUtc") or "",
        "updatedBy": config.get("updatedBy") or "",
    }), 200


@requirement_blueprint.put("/api/process-groups")
@require_role("ADMIN", "OWNER")
def save_process_groups_route():
    payload = request.get_json(silent=True) or {}
    actor_name = (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "User"
    )
    try:
        saved = save_process_groups(payload, updated_by=actor_name)
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to save process groups configuration.")
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to save Process Groups configuration.",
        }), 500

    with request_routes.database.connect() as connection:
        record_audit(
            connection,
            current_user.user_id,
            "PROCESS_GROUPS_UPDATED",
            "PROCESS_GROUP",
            "ALL",
            {"groupCount": len(saved.get("groups") or [])},
            utc_now_text(),
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "Process groups and rules updated.",
        "groups": saved.get("groups") or [],
        "updatedAtUtc": saved.get("updatedAtUtc") or "",
        "updatedBy": saved.get("updatedBy") or "",
    }), 200
