from pathlib import Path
from flask import current_app, jsonify, request, send_file
from flask_login import current_user
from app.decorators import require_role
from app.security import resolve_path_within
from src.requirement_file_manager import ACTIVE_FILE_PATH, ARCHIVE_DIRECTORY, PRODUCT_ACTIVE_DIRECTORY, PRODUCT_ARCHIVE_DIRECTORY, create_archive_metadata_path, delete_requirement_file, product_requirement_paths, PRODUCT_CATALOG_PATH, PRODUCT_CATALOG_ARCHIVE_DIRECTORY, read_product_catalog, replace_product_catalog, read_active_metadata, read_json_file, replace_requirement_file
from app.routes.admin import admin_blueprint, current_admin_name, requirement_file_information

@admin_blueprint.get(
    "/api/admin/requirements/status"
)
@require_role("ADMIN")
def requirement_library_status():
    product_files = []
    PRODUCT_ACTIVE_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )
    for product_path in sorted(
        PRODUCT_ACTIVE_DIRECTORY.glob("*.xlsx")
    ):
        metadata = read_json_file(
            product_path.with_suffix(".metadata.json")
        )
        file_info = requirement_file_information(
            product_path,
            metadata,
        )
        file_info["productCode"] = product_path.stem
        product_files.append(file_info)

    active_file = None

    if (
        ACTIVE_FILE_PATH.exists()
        and ACTIVE_FILE_PATH.is_file()
    ):
        active_file = (
            requirement_file_information(
                ACTIVE_FILE_PATH,
                read_active_metadata(),
            )
        )

    archived_files = []

    if ARCHIVE_DIRECTORY.exists():
        archive_paths = sorted(
            ARCHIVE_DIRECTORY.glob(
                "*.xlsx"
            ),
            key=lambda file_path: (
                file_path.stat().st_mtime
            ),
            reverse=True,
        )

        for archive_path in archive_paths:
            metadata_path = (
                create_archive_metadata_path(
                    archive_path
                )
            )

            archive_metadata = (
                read_json_file(
                    metadata_path
                )
            )

            archived_files.append(
                requirement_file_information(
                    archive_path,
                    archive_metadata,
                )
            )

    if PRODUCT_ARCHIVE_DIRECTORY.exists():
        for product_archive_directory in sorted(
            PRODUCT_ARCHIVE_DIRECTORY.iterdir()
        ):
            if not product_archive_directory.is_dir():
                continue
            for archive_path in sorted(
                product_archive_directory.glob("*.xlsx"),
                key=lambda file_path: file_path.stat().st_mtime,
                reverse=True,
            ):
                archive_metadata = read_json_file(
                    create_archive_metadata_path(archive_path)
                )
                file_info = requirement_file_information(
                    archive_path,
                    archive_metadata,
                )
                file_info["productCode"] = (
                    product_archive_directory.name
                )
                archived_files.append(file_info)

    response = jsonify({
        "status": "COMPLETED",
        "activeFile":
            active_file,
        "productFiles":
            product_files,

        "archivedFiles":
            archived_files,

        "archiveCount":
            len(archived_files),
    })
    response.status_code = 200
    response.headers["Cache-Control"] = "no-store"
    return response
@admin_blueprint.get("/api/admin/product-library")
@require_role("ADMIN")
def product_library_status():
    file_info = None
    if PRODUCT_CATALOG_PATH.is_file():
        file_info = requirement_file_information(
            PRODUCT_CATALOG_PATH
        )
    archives = []
    if PRODUCT_CATALOG_ARCHIVE_DIRECTORY.exists():
        archives = [
            requirement_file_information(path)
            for path in sorted(
                PRODUCT_CATALOG_ARCHIVE_DIRECTORY.glob("*.xlsx"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
        ]
    return jsonify({
        "status": "COMPLETED",
        "file": file_info,
        "products": read_product_catalog(),
        "archives": archives,
    }), 200
@admin_blueprint.get("/api/admin/product-library/download")
@require_role("ADMIN")
def download_product_library():
    if (
        not PRODUCT_CATALOG_PATH.exists()
        or not PRODUCT_CATALOG_PATH.is_file()
        or PRODUCT_CATALOG_PATH.is_symlink()
    ):
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No active Product Library is available.",
        }), 404
    response = send_file(
        PRODUCT_CATALOG_PATH,
        as_attachment=True,
        download_name="Product_Library.xlsx",
        max_age=0,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response
@admin_blueprint.post("/api/admin/product-library/upload")
@require_role("ADMIN")
def upload_product_library():
    uploaded_file = request.files.get("file")
    if uploaded_file is None:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A Product Library Excel file is required.",
        }), 400
    try:
        uploaded_by = current_user.display_name or current_user.username
        result = replace_product_catalog(
            uploaded_file,
            uploaded_by=uploaded_by,
        )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except OSError:
        current_app.logger.exception("Unable to update Product Library.")
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to update Product Library.",
        }), 500
    return jsonify({
        "status": "COMPLETED",
        "message": (
            "Product Library uploaded successfully. "
            "Products are now available for Data Requirement upload."
        ),
        "productLibrary": result,
    }), 200
@admin_blueprint.post(
    "/api/admin/requirements/upload"
)
@require_role("ADMIN")
def upload_requirement_library():
    uploaded_file = request.files.get(
        "file"
    )
    product_code = (
        request.form.get("productCode", "")
        .strip()
    )

    if uploaded_file is None:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "An Excel file is required."
            ),
        }), 400
    if not product_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A product code is required.",
        }), 400
    known_products = {
        item["productCode"].casefold()
        for item in read_product_catalog()
        if item.get("status", "").casefold() == "active"
    }
    if product_code.casefold() not in known_products:
        return jsonify({
            "status": "UNKNOWN_PRODUCT",
            "message": (
                "Upload Product_Library.xlsx first, then choose "
                "an active Product Code from that list."
            ),
        }), 400

    if not (
        uploaded_file.filename
        or ""
    ).strip():
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "The selected file does not "
                "have a filename."
            ),
        }), 400

    try:
        uploaded_by = (
            current_user.display_name
            or current_user.username
        )

        result = replace_requirement_file(
            uploaded_file,
            uploaded_by=uploaded_by,
            product_code=product_code,
        )
    except ValueError as error:
        return jsonify({
            "status": "VALIDATION_FAILED",
            "message": str(error),
        }), 400
    except PermissionError:
        current_app.logger.exception("PermissionError updating Data Requirement library.")
        return jsonify({
            "status": "FILE_LOCKED",
            "message": (
                "The active Excel file may be "
                "open in Microsoft Excel. "
                "Close the file and try again."
            ),
        }), 409
    except OSError:
        current_app.logger.exception("OSError updating Data Requirement library.")
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": (
                "Unable to update the Data "
                "Requirement library."
            ),
        }), 500
    except Exception:
        current_app.logger.exception("Unexpected error processing Data Requirement library.")
        return jsonify({
            "status": "UPDATE_FAILED",
            "message": (
                "Unable to process the uploaded "
                "Excel file."
            ),
        }), 500

    return jsonify({
        "status": "COMPLETED",
        "message": (
            "The Data Requirement library "
            "was updated successfully."
        ),
        "requirementFile": result,
    }), 200
@admin_blueprint.get(
    "/api/admin/requirements/"
    "active/download"
)
@require_role("ADMIN")
def download_active_requirement_library():
    product_code = request.args.get("productCode", "").strip()
    if product_code:
        try:
            active_path, _, _ = product_requirement_paths(
                product_code
            )
            active_path = resolve_path_within(
                PRODUCT_ACTIVE_DIRECTORY,
                active_path,
            )
        except ValueError as error:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": str(error),
            }), 400
    else:
        if ACTIVE_FILE_PATH.is_symlink():
            return jsonify({
                "status": "FORBIDDEN",
                "message": "Invalid active requirement path.",
            }), 403
        active_path = ACTIVE_FILE_PATH

    if (
        not active_path.exists()
        or not active_path.is_file()
    ):
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "The active Data Requirement "
                "file was not found."
            ),
        }), 404

    response = send_file(
        active_path,
        as_attachment=True,
        download_name=active_path.name,
        max_age=0,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_blueprint.delete("/api/admin/requirements/active")
@admin_blueprint.post("/api/admin/requirements/active/delete")
@require_role("ADMIN")
def delete_active_requirement_library():
    payload = request.get_json(silent=True)
    product_code = str(
        request.args.get("productCode")
        or (payload.get("productCode") if isinstance(payload, dict) else "")
        or ""
    ).strip()
    if not product_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A product code is required.",
        }), 400
    try:
        result = delete_requirement_file(
            product_code,
            deleted_by=current_admin_name(),
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    except FileNotFoundError as error:
        return jsonify({
            "status": "NOT_FOUND",
            "message": str(error),
        }), 404
    except PermissionError:
        current_app.logger.exception("PermissionError deleting Data Requirement library.")
        return jsonify({
            "status": "FILE_LOCKED",
            "message": (
                "The active Excel file may be open in Microsoft Excel. "
                "Close the file and try again."
            ),
        }), 409
    except OSError:
        current_app.logger.exception("OSError deleting Data Requirement library.")
        return jsonify({
            "status": "FILE_SYSTEM_ERROR",
            "message": "Unable to delete the Data Requirement library.",
        }), 500
    return jsonify({
        "status": "COMPLETED",
        "message": (
            f"Deleted active Data Requirement library for {result['productCode']} "
            f"(archived as {result['archivedFileName']})."
        ),
        "requirementFile": result,
    }), 200
@admin_blueprint.get(
    "/api/admin/requirements/"
    "archive/<string:file_name>/download"
)
@require_role("ADMIN")
def download_archived_requirement_library(
    file_name,
):
    product_code = request.args.get("productCode", "").strip()
    safe_file_name = Path(
        file_name
    ).name

    if (
        safe_file_name != file_name
        or not safe_file_name
            .lower()
            .endswith(".xlsx")
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "The archive filename is invalid."
            ),
        }), 400

    try:
        _, _, product_archive_directory = (
            product_requirement_paths(product_code)
            if product_code
            else (None, None, ARCHIVE_DIRECTORY)
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400

    try:
        file_path = resolve_path_within(
            product_archive_directory,
            product_archive_directory / safe_file_name,
        )
    except ValueError:
        return jsonify({
            "status": "FORBIDDEN",
            "message": (
                "The requested file is outside "
                "the archive directory."
            ),
        }), 403

    if (
        not file_path.exists()
        or not file_path.is_file()
    ):
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "The archived Excel file "
                "was not found."
            ),
        }), 404

    response = send_file(
        file_path,
        as_attachment=True,
        download_name=file_path.name,
        max_age=0,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response
