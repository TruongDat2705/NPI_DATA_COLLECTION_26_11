from pathlib import Path
from urllib.parse import quote

from flask import (
    Response,
    current_app,
    jsonify,
    make_response,
    redirect,
    request,
    send_file,
    send_from_directory,
)
from flask_login import current_user

from app.decorators import require_role
from app.routes.admin import STATIC_DIRECTORY, admin_blueprint, current_admin_name
from app.routes.requests import (
    database,
    forbidden_other_owner_response,
    owner_owns_request_in_connection,
    request_engine,
)
from app.security import get_csrf_token, sanitize_download_name
from src.activity import operator_assigned_to_request
from src.process_template_engine import (
    add_request_items_to_template,
    delete_template,
    existing_template_path,
    list_templates,
    load_template_metadata,
    preview_workbook,
    preview_workbook_image,
    save_template,
    template_download_path,
)


def _validated_request_for_template(product_code, process_code, request_id):
    request_data = request_engine.get(request_id)
    if request_data is None:
        return None, (jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404)
    if (
        str(request_data.get("product_code") or "").casefold() != product_code.casefold()
        or str(request_data.get("process_code") or "").casefold() != process_code.casefold()
    ):
        return None, (jsonify({
            "status": "INVALID_REQUEST",
            "message": "The request does not match this product and process.",
        }), 400)
    if current_user.approved_role == "OWNER":
        with database.connect() as connection:
            if not owner_owns_request_in_connection(connection, request_data):
                return None, forbidden_other_owner_response()
    if current_user.approved_role == "OPERATOR":
        with database.connect() as connection:
            authorized = operator_assigned_to_request(
                connection,
                request_data,
                current_user.user_id,
            )
        if not authorized:
            return None, (jsonify({
                "status": "FORBIDDEN",
                "message": "This request is not assigned to your account.",
            }), 403)
    return request_data, None


@admin_blueprint.get("/api/admin/process-templates")
@require_role("ADMIN", "OWNER")
def process_templates():
    return jsonify({
        "status": "COMPLETED",
        "templates": list_templates(),
    })


@admin_blueprint.post("/api/admin/process-templates")
@require_role("ADMIN", "OWNER")
def upload_process_template():
    product_code = request.form.get("productCode", "").strip()
    process_code = request.form.get("processCode", "").strip()
    uploaded_file = request.files.get("file")
    if not product_code or not process_code or uploaded_file is None:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Product, process and an Excel file are required.",
        }), 400
    if not (uploaded_file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        return jsonify({
            "status": "INVALID_FILE_TYPE",
            "message": "Only .xlsx and .xlsm files are supported.",
        }), 400
    try:
        metadata = save_template(
            uploaded_file,
            product_code,
            process_code,
            current_admin_name(),
        )
    except ValueError as error:
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": str(error),
        }), 422
    except Exception:
        current_app.logger.exception(
            "Unable to save process template for %s / %s.",
            product_code,
            process_code,
        )
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": "Unable to save the process template.",
        }), 422
    return jsonify({
        "status": "COMPLETED",
        "template": metadata,
    }), 201


@admin_blueprint.delete("/api/admin/process-templates/<string:product_code>/<string:process_code>")
@require_role("ADMIN", "OWNER")
def delete_process_template_route(product_code, process_code):
    try:
        deleted = delete_template(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if not deleted:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No uploaded template was found for this process.",
        }), 404
    return jsonify({
        "status": "COMPLETED",
        "message": f"Deleted process template for {product_code} / {process_code}.",
    })


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/download")
@require_role("OWNER", "OPERATOR", "ADMIN")
def download_process_template(product_code, process_code):
    request_id = request.args.get("requestId", "").strip()
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only download templates for an assigned request.",
        }), 403
    try:
        template_path, download_name = template_download_path(
            product_code,
            process_code,
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if not template_path.exists():
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No template is available for this process.",
        }), 404
    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response
        try:
            configured_path = existing_template_path(
                product_code,
                process_code,
            )
            if configured_path is None:
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "No template is available for this process.",
                }), 404
            download_file, _ = add_request_items_to_template(
                configured_path,
                request_data.get("items") or [],
                product_code=product_code,
            )
        except (OSError, ValueError, KeyError):
            current_app.logger.exception(
                "Unable to customize process template %s / %s for request %s.",
                product_code,
                process_code,
                request_id,
            )
            return jsonify({
                "status": "TEMPLATE_ERROR",
                "message": "Unable to customize the process template.",
            }), 422
        if download_file is None:
            return jsonify({
                "status": "TEMPLATE_ERROR",
                "message": "The process template has no measurement worksheet.",
            }), 422
        download_name = sanitize_download_name(
            f"{Path(download_name).stem}_{request_id}.xlsx",
            "template.xlsx",
        )
        response = send_file(
            download_file,
            as_attachment=True,
            download_name=download_name,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response
    response = send_file(
        template_path,
        as_attachment=True,
        download_name=sanitize_download_name(download_name, "template.xlsx"),
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/preview")
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_process_template(product_code, process_code):
    request_id = request.args.get("requestId", "").strip()
    sheet = request.args.get("sheet", "").strip() or None
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only preview templates for an assigned request.",
        }), 403
    try:
        source_path = existing_template_path(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if source_path is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No template is available for this process.",
        }), 404
    _, download_name = template_download_path(product_code, process_code)
    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    image_base_url = (
        f"/api/process-templates/{encoded_product}/{encoded_process}/preview/images"
    )

    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response
        try:
            customized, _ = add_request_items_to_template(
                source_path,
                request_data.get("items") or [],
                product_code=product_code,
            )
            if customized is None:
                return jsonify({
                    "status": "TEMPLATE_ERROR",
                    "message": "The process template has no measurement worksheet.",
                }), 422
            preview_name = f"{Path(download_name).stem}_{request_id}.xlsx"
            preview = preview_workbook(
                customized,
                preview_name,
                sheet=sheet,
                skip_hidden_columns=True,
            )
        except (OSError, ValueError, KeyError):
            current_app.logger.exception(
                "Unable to preview process template %s / %s for request %s.",
                product_code,
                process_code,
                request_id,
            )
            return jsonify({
                "status": "TEMPLATE_ERROR",
                "message": "Unable to preview the process template.",
            }), 422
        return jsonify({
            "status": "COMPLETED",
            "productCode": product_code,
            "processCode": process_code,
            "requestId": request_id,
            "downloadUrl": (
                f"/api/process-templates/{encoded_product}/{encoded_process}"
                f"/download?requestId={quote(request_id, safe='')}"
            ),
            "imageBaseUrl": image_base_url,
            **preview,
        })

    try:
        preview = preview_workbook(
            source_path,
            download_name,
            sheet=sheet,
            skip_hidden_columns=False,
        )
    except (OSError, ValueError, KeyError):
        current_app.logger.exception(
            "Unable to preview process template %s / %s.",
            product_code,
            process_code,
        )
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": "Unable to preview the process template.",
        }), 422
    return jsonify({
        "status": "COMPLETED",
        "productCode": product_code,
        "processCode": process_code,
        "requestId": "",
        "downloadUrl": f"/api/process-templates/{encoded_product}/{encoded_process}/download",
        "imageBaseUrl": image_base_url,
        **preview,
    })


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/preview/images/<int:image_index>")
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_process_template_image(product_code, process_code, image_index):
    request_id = request.args.get("requestId", "").strip()
    sheet = request.args.get("sheet", "").strip()
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only view template images for an assigned request.",
        }), 403
    if request_id:
        _, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response
    try:
        source_path = existing_template_path(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if source_path is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No template is available for this process.",
        }), 404
    try:
        image = preview_workbook_image(source_path, sheet, image_index)
    except (KeyError, IndexError):
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Template image was not found.",
        }), 404
    except (OSError, ValueError):
        current_app.logger.exception(
            "Unable to load template image %s for %s / %s.",
            image_index,
            product_code,
            process_code,
        )
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": "Unable to load template image.",
        }), 422
    response = Response(image["data"], mimetype=image["mimetype"])
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_blueprint.post("/api/process-templates/preview-draft")
@require_role("ADMIN", "OWNER")
def preview_process_template_draft():
    payload = request.get_json(silent=True) or {}
    product_code = str(payload.get("productCode") or "").strip()
    process_code = str(payload.get("processCode") or "").strip()
    sheet = str(payload.get("sheet") or "").strip() or None
    items = payload.get("items")
    if not product_code or not process_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Product and process codes are required.",
        }), 400
    try:
        source_path = existing_template_path(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if source_path is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No template is uploaded for this process.",
        }), 404
    _, download_name = template_download_path(product_code, process_code)
    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    image_base_url = (
        f"/api/process-templates/{encoded_product}/{encoded_process}/preview/images"
    )
    normalized_items = [
        item for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
        and str(item.get("data_code") or item.get("DataCode") or "").strip()
    ]
    try:
        if normalized_items:
            customized, _ = add_request_items_to_template(
                source_path,
                normalized_items,
                product_code=product_code,
            )
            if customized is None:
                return jsonify({
                    "status": "TEMPLATE_ERROR",
                    "message": "The process template has no measurement worksheet.",
                }), 422
            preview = preview_workbook(
                customized,
                f"{Path(download_name).stem}_DRAFT.xlsx",
                sheet=sheet,
                skip_hidden_columns=True,
            )
            draft_notice = ""
        else:
            preview = preview_workbook(
                source_path,
                download_name,
                sheet=sheet,
                skip_hidden_columns=False,
            )
            draft_notice = (
                "No data items selected yet — showing the full uploaded master template."
            )
    except (OSError, ValueError, KeyError):
        current_app.logger.exception(
            "Unable to preview draft template for %s / %s.",
            product_code,
            process_code,
        )
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": "Unable to preview draft template.",
        }), 422
    return jsonify({
        "status": "COMPLETED",
        "isDraft": True,
        "productCode": product_code,
        "processCode": process_code,
        "draftNotice": draft_notice,
        "imageBaseUrl": image_base_url,
        **preview,
    })


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/availability")
@require_role("OWNER", "OPERATOR", "ADMIN")
def process_template_availability(product_code, process_code):
    try:
        template_path, _ = template_download_path(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    available = template_path.is_file()
    response = {
        "status": "COMPLETED",
        "available": available,
    }
    if available:
        metadata = load_template_metadata(product_code, process_code) or {}
        if metadata.get("fileName"):
            response["fileName"] = metadata.get("fileName")
        if metadata.get("uploadedBy"):
            response["uploadedBy"] = metadata.get("uploadedBy")
        if metadata.get("uploadedAtUtc"):
            response["uploadedAtUtc"] = metadata.get("uploadedAtUtc")
        if metadata.get("sheets") is not None:
            response["sheets"] = metadata.get("sheets")
    return jsonify(response)


@admin_blueprint.get("/admin")
def admin_page():
    if not current_user.is_authenticated:
        return redirect("/login")
    if getattr(current_user, "must_change_password", False):
        return redirect("/")
    if (
        current_user.account_status != "ACTIVE"
        or current_user.approved_role != "ADMIN"
    ):
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Permission denied.",
        }), 403
    get_csrf_token()
    response = make_response(
        send_from_directory(str(STATIC_DIRECTORY), "admin.html")
    )
    response.headers["Cache-Control"] = "no-store"
    return response
