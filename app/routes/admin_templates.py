from io import BytesIO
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
from app.routes import requests as request_routes
from app.routes.requests import (
    forbidden_other_owner_response,
    owner_owns_request_in_connection,
)
_INITIAL_DATABASE = request_routes.database
_INITIAL_REQUEST_ENGINE = request_routes.request_engine
database = _INITIAL_DATABASE
request_engine = _INITIAL_REQUEST_ENGINE


def _active_database():
    return database if database is not _INITIAL_DATABASE else request_routes.database


def _active_request_engine():
    return request_engine if request_engine is not _INITIAL_REQUEST_ENGINE else request_routes.request_engine
from app.security import get_csrf_token, sanitize_download_name
from src.activity import operator_assigned_to_request
from src.chipping_form_parser import (
    get_fixed_template_profile,
    list_fixed_template_profiles,
)
from src.process_group_engine import resolve_group_for_process
from src.process_template_engine import (
    add_request_items_to_template,
    delete_template,
    delete_template_by_id,
    existing_template_path,
    get_or_compute_template_inspection,
    list_process_templates_for,
    list_templates,
    load_template_metadata,
    preview_workbook,
    preview_workbook_image,
    save_process_template_entry,
    save_template,
    template_download_path,
    template_paths,
    update_template_inspection,
)
from src.template_matcher import stamp_template_bytes


def _validated_request_for_template(product_code, process_code, request_id):
    request_data = _active_request_engine().get(request_id)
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
        with _active_database().connect() as connection:
            if not owner_owns_request_in_connection(connection, request_data):
                return None, forbidden_other_owner_response()
    if current_user.approved_role == "OPERATOR":
        with _active_database().connect() as connection:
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


def _resolve_fixed_profile(process_code, request_data=None, explicit_profile=None, fallback_group_default=False):
    group = resolve_group_for_process(process_code)
    allowed_profiles = {
        str(item or "").strip().upper()
        for item in ((group.get("rules") or {}).get("templateProfiles") or [])
    }
    candidate = str(explicit_profile or "").strip().upper()
    if candidate and candidate not in allowed_profiles:
        candidate = ""
    if not candidate and request_data is not None:
        candidate = str(request_data.get("template_profile") or "").strip().upper()
    if not candidate and fallback_group_default:
        profiles = (group.get("rules") or {}).get("templateProfiles") or []
        if profiles:
            candidate = str(profiles[0]).strip().upper()
    if not candidate:
        return None
    profile = get_fixed_template_profile(candidate)
    if profile and profile["assetPath"].is_file():
        return profile
    return None


@admin_blueprint.get("/api/admin/process-templates")
@require_role("ADMIN", "OWNER")
def process_templates():
    return jsonify({
        "status": "COMPLETED",
        "templates": list_templates(),
        "fixedProfiles": list_fixed_template_profiles(),
    })


@admin_blueprint.post("/api/admin/process-templates")
@require_role("ADMIN", "OWNER")
def upload_process_template():
    product_code = request.form.get("productCode", "").strip()
    process_code = request.form.get("processCode", "").strip()
    multi_mode = request.form.get("multi", "").strip() == "1"
    template_name = request.form.get("templateName", "").strip()
    uploaded_files = [
        f for f in (request.files.getlist("files") or request.files.getlist("file"))
        if f is not None and (f.filename or "").strip()
    ]
    if not product_code or not process_code or not uploaded_files:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Product, process and an Excel file are required.",
        }), 400
    for uploaded_file in uploaded_files:
        if not (uploaded_file.filename or "").lower().endswith((".xlsx", ".xlsm")):
            return jsonify({
                "status": "INVALID_FILE_TYPE",
                "message": "Only .xlsx and .xlsm files are supported.",
            }), 400
    if len(uploaded_files) == 1 and not multi_mode and not template_name:
        try:
            metadata = save_template(
                uploaded_files[0],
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
            "templates": [metadata],
        }), 201

    saved = []
    try:
        for index, uploaded_file in enumerate(uploaded_files):
            entry_name = (
                template_name
                if template_name and len(uploaded_files) == 1
                else (
                    f"{template_name} ({index + 1})"
                    if template_name
                    else ""
                )
            )
            saved.append(
                save_process_template_entry(
                    uploaded_file,
                    product_code,
                    process_code,
                    current_admin_name(),
                    template_name=entry_name,
                )
            )
    except ValueError as error:
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": str(error),
        }), 422
    except Exception:
        current_app.logger.exception(
            "Unable to save process templates for %s / %s.",
            product_code,
            process_code,
        )
        return jsonify({
            "status": "TEMPLATE_ERROR",
            "message": "Unable to save the process template.",
        }), 422
    return jsonify({
        "status": "COMPLETED",
        "template": saved[0],
        "templates": saved,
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


@admin_blueprint.delete(
    "/api/admin/process-templates/<string:product_code>/<string:process_code>/<string:template_id>"
)
@require_role("ADMIN", "OWNER")
def delete_process_template_entry_route(product_code, process_code, template_id):
    try:
        deleted = delete_template_by_id(product_code, process_code, template_id)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if not deleted:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The selected process template was not found.",
        }), 404
    return jsonify({
        "status": "COMPLETED",
        "message": f"Deleted process template {template_id} for {product_code} / {process_code}.",
    })


@admin_blueprint.get(
    "/api/admin/process-templates/<string:product_code>/<string:process_code>/<string:template_id>/inspection"
)
@require_role("ADMIN", "OWNER")
def get_process_template_inspection_route(product_code, process_code, template_id):
    try:
        metadata = get_or_compute_template_inspection(product_code, process_code, template_id)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if metadata is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The selected process template was not found.",
        }), 404
    return jsonify({
        "status": "COMPLETED",
        "template": metadata,
    })


@admin_blueprint.put(
    "/api/admin/process-templates/<string:product_code>/<string:process_code>/<string:template_id>/inspection"
)
@require_role("ADMIN", "OWNER")
def update_process_template_inspection_route(product_code, process_code, template_id):
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Inspection update payload must be an object.",
        }), 400
    inspection_payload = payload.get("inspection")
    template_name = payload.get("templateName")
    try:
        metadata = update_template_inspection(
            product_code,
            process_code,
            template_id,
            inspection_payload,
            template_name=template_name,
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if metadata is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The selected process template was not found.",
        }), 404
    return jsonify({
        "status": "COMPLETED",
        "template": metadata,
    })


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/download")
@require_role("OWNER", "OPERATOR", "ADMIN")
def download_process_template(product_code, process_code):
    request_id = request.args.get("requestId", "").strip()
    explicit_profile = request.args.get("templateProfile", "").strip()
    explicit_template_id = request.args.get("templateId", "").strip()
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only download templates for an assigned request.",
        }), 403
    request_data = None
    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response

    fixed_profile = (
        None
        if explicit_template_id
        else _resolve_fixed_profile(
            process_code,
            request_data=request_data,
            explicit_profile=explicit_profile,
            fallback_group_default=False,
        )
    )
    if fixed_profile is not None:
        download_name = sanitize_download_name(
            f"{Path(fixed_profile['fileName']).stem}_{request_id}.xlsx"
            if request_id
            else fixed_profile["fileName"],
            "template.xlsx",
        )
        raw_bytes = Path(fixed_profile["assetPath"]).read_bytes()
        try:
            stamped_bytes = stamp_template_bytes(
                raw_bytes,
                fixed_profile["code"],
                product_code=product_code,
                process_code=process_code,
                request_id=request_id,
            )
        except Exception:
            stamped_bytes = raw_bytes
        response = send_file(
            BytesIO(stamped_bytes),
            as_attachment=True,
            download_name=download_name,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            max_age=0,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    try:
        template_path, download_name = template_download_path(
            product_code,
            process_code,
            template_id=explicit_template_id or None,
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
    effective_template_id = explicit_template_id
    if not effective_template_id:
        legacy_xlsx, legacy_meta = template_paths(product_code, process_code, create_dir=False)
        if legacy_xlsx.is_file() or legacy_meta.is_file():
            effective_template_id = "LEGACY"
        else:
            entries = list_process_templates_for(product_code, process_code)
            effective_template_id = entries[0]["templateId"] if entries else "LEGACY"
    if request_id:
        try:
            configured_path = existing_template_path(
                product_code,
                process_code,
                template_id=explicit_template_id or None,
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
        raw_bytes = download_file.getvalue()
        try:
            stamped_bytes = stamp_template_bytes(
                raw_bytes,
                effective_template_id,
                product_code=product_code,
                process_code=process_code,
                request_id=request_id,
            )
        except Exception:
            stamped_bytes = raw_bytes
        download_name = sanitize_download_name(
            f"{Path(download_name).stem}_{request_id}.xlsx",
            "template.xlsx",
        )
        response = send_file(
            BytesIO(stamped_bytes),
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
    raw_bytes = template_path.read_bytes()
    try:
        stamped_bytes = stamp_template_bytes(
            raw_bytes,
            effective_template_id,
            product_code=product_code,
            process_code=process_code,
            request_id="",
        )
    except Exception:
        stamped_bytes = raw_bytes
    response = send_file(
        BytesIO(stamped_bytes),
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
    explicit_profile = request.args.get("templateProfile", "").strip()
    explicit_template_id = request.args.get("templateId", "").strip()
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only preview templates for an assigned request.",
        }), 403
    request_data = None
    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response

    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    image_base_url = (
        f"/api/process-templates/{encoded_product}/{encoded_process}/preview/images"
    )

    fixed_profile = (
        None
        if explicit_template_id
        else _resolve_fixed_profile(
            process_code,
            request_data=request_data,
            explicit_profile=explicit_profile,
            fallback_group_default=False,
        )
    )
    try:
        source_path = existing_template_path(
            product_code,
            process_code,
            template_id=explicit_template_id or None,
        )
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    if fixed_profile is not None:
        preview_name = (
            f"{Path(fixed_profile['fileName']).stem}_{request_id}.xlsx"
            if request_id
            else fixed_profile["fileName"]
        )
        preview = preview_workbook(
            fixed_profile["assetPath"],
            preview_name,
            sheet=sheet,
            skip_hidden_columns=False,
        )
        profile_query = f"templateProfile={quote(fixed_profile['code'], safe='')}"
        download_query = (
            f"requestId={quote(request_id, safe='')}&{profile_query}"
            if request_id
            else profile_query
        )
        return jsonify({
            "status": "COMPLETED",
            "productCode": product_code,
            "processCode": process_code,
            "requestId": request_id,
            "templateProfile": fixed_profile["code"],
            "templateProfileLabel": fixed_profile["label"],
            "downloadUrl": (
                f"/api/process-templates/{encoded_product}/{encoded_process}"
                f"/download?{download_query}"
            ),
            "imageBaseUrl": image_base_url,
            **preview,
        })
    if source_path is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No template is available for this process.",
        }), 404
    _, download_name = template_download_path(
        product_code,
        process_code,
        template_id=explicit_template_id or None,
    )
    tpl_query = (
        f"templateId={quote(explicit_template_id, safe='')}"
        if explicit_template_id
        else ""
    )

    if request_id:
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
        dl_q = f"requestId={quote(request_id, safe='')}" + (f"&{tpl_query}" if tpl_query else "")
        return jsonify({
            "status": "COMPLETED",
            "productCode": product_code,
            "processCode": process_code,
            "requestId": request_id,
            "templateId": explicit_template_id,
            "downloadUrl": (
                f"/api/process-templates/{encoded_product}/{encoded_process}"
                f"/download?{dl_q}"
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
    dl_suffix = f"?{tpl_query}" if tpl_query else ""
    return jsonify({
        "status": "COMPLETED",
        "productCode": product_code,
        "processCode": process_code,
        "requestId": "",
        "templateId": explicit_template_id,
        "downloadUrl": f"/api/process-templates/{encoded_product}/{encoded_process}/download{dl_suffix}",
        "imageBaseUrl": image_base_url,
        **preview,
    })


@admin_blueprint.get("/api/process-templates/<string:product_code>/<string:process_code>/preview/images/<int:image_index>")
@require_role("OWNER", "OPERATOR", "ADMIN")
def preview_process_template_image(product_code, process_code, image_index):
    request_id = request.args.get("requestId", "").strip()
    sheet = request.args.get("sheet", "").strip()
    explicit_profile = request.args.get("templateProfile", "").strip()
    explicit_template_id = request.args.get("templateId", "").strip()
    if current_user.approved_role == "OPERATOR" and not request_id:
        return jsonify({
            "status": "FORBIDDEN",
            "message": "Operators can only view template images for an assigned request.",
        }), 403
    request_data = None
    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response
    fixed_profile = (
        None
        if explicit_template_id
        else _resolve_fixed_profile(
            process_code,
            request_data=request_data,
            explicit_profile=explicit_profile,
            fallback_group_default=False,
        )
    )
    if fixed_profile is not None:
        source_path = fixed_profile["assetPath"]
    else:
        try:
            source_path = existing_template_path(
                product_code,
                process_code,
                template_id=explicit_template_id or None,
            )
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
    explicit_profile = str(payload.get("templateProfile") or "").strip()
    explicit_template_id = str(payload.get("templateId") or "").strip()
    items = payload.get("items")
    if not product_code or not process_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Product and process codes are required.",
        }), 400
    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    image_base_url = (
        f"/api/process-templates/{encoded_product}/{encoded_process}/preview/images"
    )
    fixed_profile = (
        None
        if explicit_template_id
        else _resolve_fixed_profile(
            process_code,
            explicit_profile=explicit_profile,
            fallback_group_default=False,
        )
    )
    if fixed_profile is not None:
        preview = preview_workbook(
            fixed_profile["assetPath"],
            fixed_profile["fileName"],
            sheet=sheet,
            skip_hidden_columns=False,
        )
        return jsonify({
            "status": "COMPLETED",
            "isDraft": True,
            "productCode": product_code,
            "processCode": process_code,
            "templateProfile": fixed_profile["code"],
            "templateProfileLabel": fixed_profile["label"],
            "draftNotice": f"Fixed form template: {fixed_profile['label']}",
            "imageBaseUrl": image_base_url,
            **preview,
        })
    try:
        source_path = existing_template_path(
            product_code,
            process_code,
            template_id=explicit_template_id or None,
        )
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
    _, download_name = template_download_path(
        product_code,
        process_code,
        template_id=explicit_template_id or None,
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
    request_id = request.args.get("requestId", "").strip()
    explicit_profile = request.args.get("templateProfile", "").strip()
    explicit_template_id = request.args.get("templateId", "").strip()
    request_data = None
    if request_id:
        request_data, error_response = _validated_request_for_template(
            product_code,
            process_code,
            request_id,
        )
        if error_response is not None:
            return error_response
    fixed_profile = (
        None
        if explicit_template_id
        else _resolve_fixed_profile(
            process_code,
            request_data=request_data,
            explicit_profile=explicit_profile,
            fallback_group_default=False,
        )
    )
    try:
        template_path, _ = template_download_path(
            product_code,
            process_code,
            template_id=explicit_template_id or None,
        )
        uploaded_list = list_process_templates_for(product_code, process_code)
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400
    available = template_path.is_file() or bool(uploaded_list) or fixed_profile is not None
    encoded_product = quote(product_code, safe="")
    encoded_process = quote(process_code, safe="")
    response = {
        "status": "COMPLETED",
        "available": available,
        "templates": [
            {
                "templateId": item.get("templateId", "LEGACY"),
                "templateName": item.get("templateName") or item.get("fileName"),
                "fileName": item.get("fileName"),
                "uploadedBy": item.get("uploadedBy"),
                "uploadedAtUtc": item.get("uploadedAtUtc"),
                "sheets": item.get("sheets") or [],
                "inspectionSummary": (item.get("inspection") or {}).get("summary"),
                "downloadUrl": (
                    f"/api/process-templates/{encoded_product}/{encoded_process}"
                    f"/download?templateId={quote(str(item.get('templateId') or 'LEGACY'), safe='')}"
                ),
                "previewUrl": (
                    f"/api/process-templates/{encoded_product}/{encoded_process}"
                    f"/preview?templateId={quote(str(item.get('templateId') or 'LEGACY'), safe='')}"
                ),
            }
            for item in uploaded_list
        ],
    }
    if fixed_profile is not None:
        response["fileName"] = fixed_profile["fileName"]
        response["templateProfile"] = fixed_profile["code"]
        response["templateProfileLabel"] = fixed_profile["label"]
    elif uploaded_list or template_path.is_file():
        metadata = (
            load_template_metadata(product_code, process_code, template_id=explicit_template_id or None)
            or (uploaded_list[0] if uploaded_list else {})
        )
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
