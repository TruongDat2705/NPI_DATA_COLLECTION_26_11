"""Process Group and Rule Engine configuration for request creation, templates, and parsing."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading

from src.database import get_application_root
from src.excel_safety import safe_load_workbook

_GROUP_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,63}$")
_PROCESS_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,99}$")
_CUSTOM_FIELD_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
_RESERVED_CUSTOM_FIELD_CODES = frozenset({
    "laserscribe",
    "lotid",
    "quantity",
    "build",
    "priority",
    "duedate",
    "note",
    "groupname",
})
_GROUP_LOCK = threading.RLock()

AVAILABLE_EXTRA_FIELDS = (
    {
        "code": "laserscribe",
        "label": "Laserscribe",
        "description": "Show Laserscribe field next to Lot ID and Quantity when creating requests.",
    },
)

AVAILABLE_TEMPLATE_PROFILES = (
    {
        "code": "CHIPPING_STANDARD",
        "label": "Chipping Standard (Backside: Thickness only)",
        "description": "Standard fixed Chipping form (Back Side: CH1/CH2 Thickness).",
    },
    {
        "code": "CHIPPING_BACKSIDE_LENGTH",
        "label": "Chipping Extended (Backside: Thickness & Length)",
        "description": "Extended fixed Chipping form (Back Side: CH1/CH2 Thickness + Length).",
    },
)

ALLOWED_EXTRA_FIELDS = frozenset(item["code"] for item in AVAILABLE_EXTRA_FIELDS)
ALLOWED_TEMPLATE_PROFILES = frozenset(item["code"] for item in AVAILABLE_TEMPLATE_PROFILES)
ALLOWED_PARSER_TYPES = frozenset({"STANDARD_ANALYSIS_CONFIG", "CHIPPING_FIXED_FORM"})

DEFAULT_PROCESS_GROUPS_CONFIG = {
    "version": 1,
    "groups": [
        {
            "groupCode": "WAFER_SAW",
            "groupName": "Wafer Saw",
            "description": "Wafer Saw processes (Wafer Saw Wash / AOI Post Saw) with Laserscribe tracking and fixed Chipping Excel forms.",
            "processCodes": ["WAFER_SAW_WASH", "AOI_POST_SAW"],
            "isDefault": False,
            "rules": {
                "extraRequestFields": ["laserscribe"],
                "templateProfiles": ["CHIPPING_STANDARD", "CHIPPING_BACKSIDE_LENGTH"],
                "parserType": "CHIPPING_FIXED_FORM",
                "highlightTopBackMax": False,
                "customFields": [],
            },
        },
        {
            "groupCode": "DEFAULT",
            "groupName": "Default Process Group",
            "description": "Default rules for all processes not assigned to a specialized group.",
            "processCodes": [],
            "isDefault": True,
            "rules": {
                "extraRequestFields": [],
                "templateProfiles": [],
                "parserType": "STANDARD_ANALYSIS_CONFIG",
                "highlightTopBackMax": False,
                "customFields": [],
            },
        },
    ],
}


def get_config_root():
    configured_root = os.getenv("NPI_CONFIG_ROOT", "").strip()
    if configured_root:
        return Path(configured_root).expanduser().resolve()
    return (get_application_root() / "config").resolve()


def get_process_groups_path():
    return get_config_root() / "process_groups.json"


def _slug_custom_field_code(label):
    slug = re.sub(r"[^a-z0-9]+", "_", str(label or "").strip().lower()).strip("_")
    if slug and not slug[0].isalpha():
        slug = f"f_{slug}"
    return slug[:48]


def _normalize_custom_fields(raw_fields):
    fields = raw_fields if raw_fields is not None else []
    if not isinstance(fields, list):
        raise ValueError("customFields must be a list.")
    if len(fields) > 20:
        raise ValueError("Each process group may define at most 20 custom fields.")
    seen_codes = set()
    normalized = []
    for raw in fields:
        if not isinstance(raw, dict):
            raise ValueError("Each custom field definition must be an object.")
        label = str(raw.get("label") or "").strip()[:80]
        if not label:
            raise ValueError("Each custom field requires a Label.")
        raw_code = str(raw.get("code") or "").strip().lower()
        code = raw_code or _slug_custom_field_code(label)
        if not _CUSTOM_FIELD_CODE_RE.fullmatch(code):
            raise ValueError(
                f"Custom field key '{code}' must be 2–48 lowercase letters, digits, or underscores starting with a letter."
            )
        if code in _RESERVED_CUSTOM_FIELD_CODES:
            raise ValueError(f"Custom field key '{code}' is reserved.")
        if code in seen_codes:
            raise ValueError(f"Duplicate custom field key '{code}'.")
        seen_codes.add(code)
        placeholder = str(raw.get("placeholder") or "").strip()[:120]
        normalized.append({
            "code": code,
            "label": label,
            "placeholder": placeholder,
            "required": bool(raw.get("required", False)),
        })
    return normalized


def _normalize_rules(raw_rules):
    rules = raw_rules if isinstance(raw_rules, dict) else {}
    raw_extra = rules.get("extraRequestFields") or []
    if not isinstance(raw_extra, list):
        raise ValueError("extraRequestFields must be a list.")
    extra_fields = []
    for item in raw_extra:
        code = str(item or "").strip()
        if code not in ALLOWED_EXTRA_FIELDS:
            raise ValueError(f"Unsupported extra request field rule: {code}")
        if code not in extra_fields:
            extra_fields.append(code)

    raw_profiles = rules.get("templateProfiles") or []
    if not isinstance(raw_profiles, list):
        raise ValueError("templateProfiles must be a list.")
    template_profiles = []
    for item in raw_profiles:
        code = str(item or "").strip().upper()
        if code not in ALLOWED_TEMPLATE_PROFILES:
            raise ValueError(f"Unsupported template profile rule: {code}")
        if code not in template_profiles:
            template_profiles.append(code)

    parser_type = str(rules.get("parserType") or "STANDARD_ANALYSIS_CONFIG").strip().upper()
    if parser_type not in ALLOWED_PARSER_TYPES:
        raise ValueError(f"Unsupported parserType rule: {parser_type}")

    highlight_top_back_max = bool(rules.get("highlightTopBackMax", False))
    custom_fields = _normalize_custom_fields(rules.get("customFields"))
    return {
        "extraRequestFields": extra_fields,
        "templateProfiles": template_profiles,
        "parserType": parser_type,
        "highlightTopBackMax": highlight_top_back_max,
        "customFields": custom_fields,
    }


def _normalize_group_config(raw_config):
    if not isinstance(raw_config, dict):
        raise ValueError("Process groups configuration must be a JSON object.")
    raw_groups = raw_config.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ValueError("Process groups must be a non-empty list.")

    seen_group_codes = set()
    assigned_processes = {}
    normalized_groups = []
    default_group = None

    for raw_group in raw_groups:
        if not isinstance(raw_group, dict):
            raise ValueError("Each process group must be an object.")
        group_code = str(raw_group.get("groupCode") or "").strip().upper()
        if not _GROUP_CODE_RE.fullmatch(group_code):
            raise ValueError(
                "Group Code must be 2–64 characters using letters, digits, hyphens, or underscores."
            )
        if group_code in seen_group_codes:
            raise ValueError(f"Duplicate groupCode '{group_code}'.")
        seen_group_codes.add(group_code)

        group_name = str(raw_group.get("groupName") or group_code).strip()[:120]
        if not group_name:
            raise ValueError(f"Group '{group_code}' requires a Group Name.")
        description = str(raw_group.get("description") or "").strip()[:500]
        is_default = group_code == "DEFAULT" or bool(raw_group.get("isDefault", False))
        if group_code == "DEFAULT":
            is_default = True

        raw_process_codes = raw_group.get("processCodes") or []
        if not isinstance(raw_process_codes, list):
            raise ValueError(f"processCodes for group '{group_code}' must be a list.")
        process_codes = []
        if not is_default:
            for item in raw_process_codes:
                code = str(item or "").strip().upper()
                if not code:
                    continue
                if not _PROCESS_CODE_RE.fullmatch(code):
                    raise ValueError(f"Invalid Process Code '{code}' in group '{group_code}'.")
                if code in assigned_processes and assigned_processes[code] != group_code:
                    raise ValueError(
                        f"Process '{code}' cannot belong to both '{assigned_processes[code]}' and '{group_code}'."
                    )
                assigned_processes[code] = group_code
                if code not in process_codes:
                    process_codes.append(code)

        rules = _normalize_rules(raw_group.get("rules"))
        normalized = {
            "groupCode": group_code,
            "groupName": group_name,
            "description": description,
            "processCodes": process_codes,
            "isDefault": is_default,
            "rules": rules,
        }
        if group_code == "DEFAULT":
            default_group = normalized
        else:
            normalized_groups.append(normalized)

    if default_group is None:
        default_group = deepcopy(
            next(g for g in DEFAULT_PROCESS_GROUPS_CONFIG["groups"] if g["groupCode"] == "DEFAULT")
        )
    normalized_groups.append(default_group)
    return {
        "version": int(raw_config.get("version") or 1),
        "updatedAtUtc": raw_config.get("updatedAtUtc") or "",
        "updatedBy": raw_config.get("updatedBy") or "",
        "groups": normalized_groups,
    }


def load_process_groups(config_path=None):
    target = Path(config_path) if config_path else get_process_groups_path()
    with _GROUP_LOCK:
        if not target.is_file():
            return deepcopy(DEFAULT_PROCESS_GROUPS_CONFIG)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return _normalize_group_config(raw)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return deepcopy(DEFAULT_PROCESS_GROUPS_CONFIG)


def save_process_groups(payload, updated_by="", config_path=None):
    normalized = _normalize_group_config(payload)
    normalized["updatedAtUtc"] = datetime.now(timezone.utc).isoformat()
    normalized["updatedBy"] = str(updated_by or "").strip()

    target = Path(config_path) if config_path else get_process_groups_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    with _GROUP_LOCK:
        try:
            with temp_path.open("w", encoding="utf-8") as handle:
                json.dump(normalized, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)
    return normalized


def resolve_group_for_process(process_code, config=None):
    groups_data = config or load_process_groups()
    target_code = str(process_code or "").strip().upper()
    default_group = None
    for group in groups_data.get("groups") or []:
        if group.get("groupCode") == "DEFAULT":
            default_group = group
            continue
        if target_code and target_code in {
            str(code or "").strip().upper() for code in (group.get("processCodes") or [])
        }:
            return group
    return default_group or deepcopy(DEFAULT_PROCESS_GROUPS_CONFIG["groups"][-1])


def resolve_rules_for_processes(process_codes, config=None):
    groups_data = config or load_process_groups()
    extra_fields = []
    template_profiles = []
    custom_fields_by_code = {}
    per_process = {}
    highlight_top_back_max = False

    for raw_code in process_codes or []:
        code = str(raw_code or "").strip()
        if not code:
            continue
        group = resolve_group_for_process(code, config=groups_data)
        rules = group.get("rules") or {}
        per_process[code.upper()] = {
            "groupCode": group["groupCode"],
            "groupName": group["groupName"],
            "rules": rules,
        }
        for field in rules.get("extraRequestFields") or []:
            if field not in extra_fields:
                extra_fields.append(field)
        for profile in rules.get("templateProfiles") or []:
            if profile not in template_profiles:
                template_profiles.append(profile)
        for cf in rules.get("customFields") or []:
            cf_code = cf["code"]
            if cf_code not in custom_fields_by_code:
                custom_fields_by_code[cf_code] = dict(cf)
            else:
                existing = custom_fields_by_code[cf_code]
                existing["required"] = bool(existing["required"] or cf.get("required"))
                if not existing.get("placeholder") and cf.get("placeholder"):
                    existing["placeholder"] = cf["placeholder"]
        if rules.get("highlightTopBackMax"):
            highlight_top_back_max = True

    return {
        "extraRequestFields": extra_fields,
        "templateProfiles": template_profiles,
        "highlightTopBackMax": highlight_top_back_max,
        "customFields": list(custom_fields_by_code.values()),
        "byProcess": per_process,
    }


def assign_process_to_group(process_code, group_code, updated_by="", config_path=None):
    normalized_process = str(process_code or "").strip().upper()
    normalized_group = str(group_code or "DEFAULT").strip().upper()
    if not _PROCESS_CODE_RE.fullmatch(normalized_process):
        raise ValueError(f"Invalid Process Code '{process_code}'.")
    with _GROUP_LOCK:
        current = load_process_groups(config_path=config_path)
        target_exists = any(
            g.get("groupCode") == normalized_group for g in current.get("groups") or []
        )
        if not target_exists:
            raise ValueError(f"Process Group '{group_code}' does not exist.")
        for group in current["groups"]:
            codes = [
                code for code in (group.get("processCodes") or [])
                if str(code).strip().upper() != normalized_process
            ]
            if group["groupCode"] == normalized_group and normalized_group != "DEFAULT":
                codes.append(normalized_process)
            group["processCodes"] = codes
        return save_process_groups(current, updated_by=updated_by, config_path=config_path)


def list_known_processes(products_dir=None):
    target_dir = Path(products_dir) if products_dir else (get_config_root() / "products")
    if not target_dir.is_dir():
        return []
    discovered = {}
    for xlsx_path in sorted(target_dir.glob("*.xlsx")):
        if xlsx_path.name.startswith("~$"):
            continue
        try:
            workbook = safe_load_workbook(xlsx_path, allow_macros=False, data_only=True, read_only=True)
        except Exception:
            continue
        try:
            if "ProcessLibrary" not in workbook.sheetnames:
                continue
            rows = workbook["ProcessLibrary"].iter_rows(values_only=True)
            headers = [str(col or "").strip() for col in next(rows, ())]
            for row in rows:
                if not any(row):
                    continue
                record = dict(zip(headers, row))
                code = str(record.get("ProcessCode") or "").strip().upper()
                name = str(record.get("ProcessName") or code).strip()
                if code and code not in discovered:
                    discovered[code] = {"processCode": code, "processName": name}
        finally:
            workbook.close()
    return [discovered[key] for key in sorted(discovered)]
