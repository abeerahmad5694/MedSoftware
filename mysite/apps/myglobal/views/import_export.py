"""
Import / Export Module — Inventory (and extensible to other models)
─────────────────────────────────────────────────────────────────
Features
  • Zero third-party libraries — only Python builtins (csv, io, re, unicodedata)
  • Column mapping: user picks which CSV header maps to which system field
  • Auto-create related FK rows (Brand, Category, SubCategory, Manufacturer,
    Unit, Location) when they don't exist
  • Special-character sanitisation on every inbound string
  • Per-row result reporting (created / updated / skipped / error)
  • CSV export with selected fields
"""

import csv
import io
import re
import unicodedata
import json
import logging
from decimal import Decimal, InvalidOperation

from django.shortcuts import render
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required
from django.db import transaction

from apps.inventory.models import (
    Inventory, ItemBrand, ItemCategory, ItemSubCategory,
    ItemCompany, Unit, Location,
)

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════
#  FIELD REGISTRY
# ═══════════════════════════════════════════════════════════════

FIELD_GROUPS = [
    {
        "group": "Basic Info",
        "icon": "fa-box",
        "fields": [
            {"key": "prod_name",     "label": "Product Name",      "required": True,  "type": "str"},
            {"key": "alias_name",    "label": "Alias / Short Name", "required": False, "type": "str"},
            {"key": "prod_name_ur",  "label": "Urdu Name",          "required": False, "type": "str"},
            {"key": "barcode",       "label": "Barcode",            "required": False, "type": "str"},
            {"key": "manualbc",      "label": "Manual Barcode",     "required": False, "type": "str"},
            {"key": "barcode2",      "label": "Barcode 2",          "required": False, "type": "str"},
            # {"key": "tracking_type",      "label": "Serial Tracking",          "required": False, "type": "str"},
        ],
    },
    {
        "group": "Classification",
        "icon": "fa-tags",
        "fields": [
            {"key": "brand",        "label": "Brand",        "required": False, "type": "fk", "fk_model": "ItemBrand"},
            {"key": "manufacturer", "label": "Manufacturer", "required": False, "type": "fk", "fk_model": "ItemCompany"},
            {"key": "category",     "label": "Category",     "required": False, "type": "fk", "fk_model": "ItemCategory"},
            {"key": "subcategory",  "label": "Sub-Category", "required": False, "type": "fk", "fk_model": "ItemSubCategory"},
        ],
    },
    {
        "group": "Pricing",
        "icon": "fa-tag",
        "fields": [
            {"key": "base_price",          "label": "Base / Sale Price",   "required": False, "type": "decimal"},
            {"key": "ws_price",            "label": "Wholesale Price",     "required": False, "type": "decimal"},
            {"key": "market_price",        "label": "Market Price",        "required": False, "type": "decimal"},
            {"key": "cost",                "label": "Cost Price",          "required": False, "type": "decimal"},
            {"key": "last_pur_price",      "label": "Last Purchase Price", "required": False, "type": "decimal"},
            {"key": "base_disc_per",       "label": "Base Discount %",     "required": False, "type": "decimal"},
            {"key": "ws_disc_per",         "label": "WS Discount %",       "required": False, "type": "decimal"},
            {"key": "min_base_sale_price", "label": "Min Sale Price",      "required": False, "type": "decimal"},
        ],
    },
    {
        "group": "Carton / Dozen Packing",
        "icon": "fa-cubes",
        "fields": [
            {"key": "carton_price", "label": "Carton Price", "required": False, "type": "decimal"},
            {"key": "carton_qty",   "label": "Carton Qty",   "required": False, "type": "int"},
            {"key": "dzn_price",    "label": "Dozen Price",  "required": False, "type": "decimal"},
            {"key": "dzn_qty",      "label": "Dozen Qty",    "required": False, "type": "int"},
        ],
    },
    {
        "group": "Units & Location",
        "icon": "fa-map-marker-alt",
        "fields": [
            {"key": "base_uom",         "label": "Base Unit (UOM)",   "required": False, "type": "fk", "fk_model": "Unit"},
            {"key": "carton_uom",       "label": "Carton Unit (UOM)", "required": False, "type": "fk", "fk_model": "Unit"},
            {"key": "dzn_uom",          "label": "Dozen Unit (UOM)",  "required": False, "type": "fk", "fk_model": "Unit"},
            {"key": "product_location", "label": "Location",          "required": False, "type": "fk", "fk_model": "Location"},
        ],
    },
    {
        "group": "Stock Levels",
        "icon": "fa-chart-bar",
        "fields": [
            {"key": "bal_qty",   "label": "Opening / Balance Qty", "required": False, "type": "int"},
            {"key": "min_stock", "label": "Min Stock",             "required": False, "type": "int"},
            {"key": "max_stock", "label": "Max Stock",             "required": False, "type": "int"},
            {"key": "reorder",   "label": "Reorder Level",         "required": False, "type": "int"},
        ],
    },
    {
        "group": "Medicine / Pharma",
        "icon": "fa-pills",
        "fields": [
            {"key": "salt_composition", "label": "Salt / Composition", "required": False, "type": "str"},
            {"key": "generic_group",    "label": "Generic Group",      "required": False, "type": "str"},
            {"key": "strength",         "label": "Strength",           "required": False, "type": "str"},
            {"key": "registration_no",  "label": "Registration No",    "required": False, "type": "str"},
        ],
    },
    {
        "group": "Tech / Serial Items",
        "icon": "fa-laptop",
        "fields": [
            {"key": "tracking_type", "label": "Tracking Type (SERIAL/NONE)", "required": False, "type": "str"},
            {"key": "model_no",   "label": "Model No",        "required": False, "type": "str"},
            {"key": "processor",  "label": "Processor",       "required": False, "type": "str"},
            {"key": "ram",        "label": "RAM",             "required": False, "type": "str"},
            {"key": "storage",    "label": "Storage",         "required": False, "type": "str"},
            {"key": "color",      "label": "Color",           "required": False, "type": "str"},
            {"key": "model_year", "label": "Model Year",      "required": False, "type": "str"},
            {"key": "serial_no",  "label": "Serial / IMEI 1","required": False, "type": "str"},
            {"key": "serial_no2", "label": "Serial / IMEI 2","required": False, "type": "str"},
        ],
    },
    {
        "group": "Misc",
        "icon": "fa-sliders-h",
        "fields": [
            {"key": "salesman_commission", "label": "Salesman Commission", "required": False, "type": "decimal"},
            {"key": "active",              "label": "Active (1/0)",        "required": False, "type": "bool"},
        ],
    },
]

FIELD_META = {f["key"]: f for grp in FIELD_GROUPS for f in grp["fields"]}

FK_MODEL_MAP = {
    "ItemBrand":       ItemBrand,
    "ItemCategory":    ItemCategory,
    "ItemSubCategory": ItemSubCategory,
    "ItemCompany":     ItemCompany,
    "Unit":            Unit,
    "Location":        Location,
}

EXPORT_FIELDS = [
    {"key": "inv_id",             "label": "ID"},
    {"key": "prod_name",          "label": "Product Name"},
    {"key": "alias_name",         "label": "Alias"},
    {"key": "barcode",            "label": "Barcode"},
    {"key": "manualbc",           "label": "Manual Barcode"},
    {"key": "brand",              "label": "Brand"},
    {"key": "manufacturer",       "label": "Manufacturer"},
    {"key": "category",           "label": "Category"},
    {"key": "subcategory",        "label": "Sub-Category"},
    {"key": "base_price",         "label": "Base Price"},
    {"key": "ws_price",           "label": "WS Price"},
    {"key": "market_price",       "label": "Market Price"},
    {"key": "cost",               "label": "Cost"},
    {"key": "last_pur_price",     "label": "Last Pur. Price"},
    {"key": "carton_price",       "label": "Carton Price"},
    {"key": "carton_qty",         "label": "Carton Qty"},
    {"key": "dzn_price",          "label": "Dozen Price"},
    {"key": "dzn_qty",            "label": "Dozen Qty"},
    {"key": "bal_qty",            "label": "Balance Qty"},
    {"key": "min_stock",          "label": "Min Stock"},
    {"key": "max_stock",          "label": "Max Stock"},
    {"key": "reorder",            "label": "Reorder Level"},
    {"key": "base_uom",           "label": "Base UOM"},
    {"key": "carton_uom",         "label": "Carton UOM"},
    {"key": "dzn_uom",            "label": "Dozen UOM"},
    {"key": "product_location",   "label": "Location"},
    {"key": "salt_composition",   "label": "Salt/Composition"},
    {"key": "generic_group",      "label": "Generic Group"},
    {"key": "strength",           "label": "Strength"},
    {"key": "registration_no",    "label": "Registration No"},
    {"key": "tracking_type",      "label": "Tracking Type"},
    {"key": "model_no",           "label": "Model No"},
    {"key": "processor",          "label": "Processor"},
    {"key": "ram",                "label": "RAM"},
    {"key": "storage",            "label": "Storage"},
    {"key": "color",              "label": "Color"},
    {"key": "serial_no",          "label": "Serial/IMEI 1"},
    {"key": "active",             "label": "Active"},
    {"key": "dateent",            "label": "Created At"},
    {"key": "updated_at",         "label": "Updated At"},
]


# ═══════════════════════════════════════════════════════════════
#  SANITISATION HELPERS
# ═══════════════════════════════════════════════════════════════

_STRIP_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_SQL_INJECT_RE = re.compile(
    r"(--|;|/\*|\*/|xp_|exec\s+|drop\s+table|truncate\s+|delete\s+from|insert\s+into|union\s+select)",
    re.IGNORECASE,
)


def sanitise_string(value, max_len=500, sanitize_level="standard"):
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    # Unicode normalize
    value = unicodedata.normalize("NFKC", value)
    # Strip dangerous control characters (0-8, 11-12, 14-31, 127)
    value = _STRIP_RE.sub("", value)
    
    # Strip potential formula injection in spreadsheets
    if value and value[0] in ("=", "+", "-", "@"):
        value = "'" + value

    # Neutralize script/HTML injection
    value = value.replace("<script", "&lt;script").replace("</script>", "&lt;/script&gt;")
    value = value.replace("<iframe", "&lt;iframe").replace("</iframe>", "&lt;/iframe&gt;")

    # Strict mode: strip out noisy characters like #$%^&*~`| if requested
    if sanitize_level == "strict":
        # Keep alphanumeric, basic punctuation, spaces, and Urdu/Arabic letters
        value = re.sub(r'[#\$%\^&\*\~`\|\{\}\<\>\;\\]', '', value)

    if _SQL_INJECT_RE.search(value):
        logger.warning("Possible SQL-inject pattern in import data: %r", value[:80])
    return value.strip()[:max_len]


def to_decimal(raw):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        clean = str(raw).replace(",", "").replace("$", "").replace("Rs", "").replace("PKR", "").strip()
        return Decimal(clean)
    except (InvalidOperation, TypeError, ValueError):
        return None


def to_int(raw):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        clean = str(raw).replace(",", "").strip()
        # Handle decimal floats passed for integer fields (e.g. 10.0 -> 10)
        return int(float(clean))
    except (ValueError, TypeError):
        return None


def to_bool(raw):
    if raw is None or str(raw).strip() == "":
        return None
    return str(raw).strip().lower() in ("1", "true", "yes", "y", "active")


# ═══════════════════════════════════════════════════════════════
#  FK RESOLUTION
# ═══════════════════════════════════════════════════════════════

def resolve_fk(model_cls, name, company, branch, auto_create=True):
    name = sanitise_string(name, 100)
    if not name:
        return None
    # Use filter().first() to avoid MultipleObjectsReturned or FieldError
    obj = model_cls.objects.filter(
        name__iexact=name,
        company=company,
        branch=branch
    ).first()
    if not obj and auto_create:
        obj = model_cls.objects.create(
            name=name,
            company=company,
            branch=branch
        )
    return obj


# ═══════════════════════════════════════════════════════════════
#  CSV PARSE
# ═══════════════════════════════════════════════════════════════

def parse_csv_bytes(raw_bytes):
    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("Could not decode the file. Use UTF-8 or Latin-1 encoding.")

    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    rows = list(reader)
    return [h.strip() for h in headers if h], rows


def _get_company_branch(request):
    """Return (company, branch) for the logged-in user with robust fallbacks."""
    try:
        profile = getattr(request.user, "userprofile", None)
        if profile and profile.company and profile.branch:
            return profile.company, profile.branch
    except Exception:
        pass
    company = getattr(request.user, "company", None)
    branch  = getattr(request.user, "branch", None)
    if company and branch:
        return company, branch
    from apps.configuration.models import Company, Branch
    company = Company.objects.first()
    branch = Branch.objects.first()
    return company, branch


# ═══════════════════════════════════════════════════════════════
#  VIEWS
# ═══════════════════════════════════════════════════════════════

@login_required
def import_export_page(request):
    ctx = {
        "field_groups":    FIELD_GROUPS,
        "export_fields":   EXPORT_FIELDS,
        "field_meta_json": json.dumps(FIELD_META, default=str),
    }
    return render(request, "myglobal/import_export.html", ctx)


@login_required
@require_http_methods(["POST"])
def upload_csv_preview(request):
    """Upload CSV → return headers + first-5-row preview."""
    f = request.FILES.get("csv_file")
    if not f:
        return JsonResponse({"ok": False, "error": "No file uploaded."}, status=400)
    if not f.name.lower().endswith(".csv"):
        return JsonResponse({"ok": False, "error": "Only CSV files are accepted."}, status=400)
    if f.size > 10 * 1024 * 1024:
        return JsonResponse({"ok": False, "error": "File too large (max 10 MB)."}, status=400)

    try:
        raw = f.read()
        headers, rows = parse_csv_bytes(raw)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    request.session["ie_csv_data"]    = raw.decode("latin-1")
    request.session["ie_csv_headers"] = headers

    return JsonResponse({
        "ok": True,
        "headers":    headers,
        "preview":    rows[:5],
        "total_rows": len(rows),
    })


@login_required
@require_http_methods(["POST"])
def execute_import(request):
    """
    Accepts JSON: { mapping, update_existing, match_field }
    Uses session-stored CSV from upload_csv_preview.
    """
    try:
        body = json.loads(request.body)
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    mapping         = body.get("mapping", {})
    update_existing = body.get("update_existing", False)
    match_field     = body.get("match_field", "barcode")
    sanitize_level  = body.get("sanitize_level", "standard")
    auto_create_fk  = body.get("auto_create_fk", True)

    if not mapping:
        return JsonResponse({"ok": False, "error": "Column mapping is required."}, status=400)

    csv_latin = request.session.get("ie_csv_data")
    if not csv_latin:
        return JsonResponse({"ok": False, "error": "No uploaded CSV found. Please upload again."}, status=400)

    try:
        raw_bytes = csv_latin.encode("latin-1")
        _, rows = parse_csv_bytes(raw_bytes)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": f"CSV parse error: {exc}"}, status=400)

    company, branch = _get_company_branch(request)
    if not company or not branch:
        return JsonResponse({"ok": False, "error": "Could not determine company/branch for user."}, status=400)

    results = []
    created_count = updated_count = skipped_count = error_count = 0

    with transaction.atomic():
        for row_num, row in enumerate(rows, start=2):
            row_result = {"row": row_num, "status": "", "message": "", "name": ""}
            try:
                field_values = {}
                for sys_key, csv_col in mapping.items():
                    raw_val = row.get(csv_col, "") or ""
                    meta    = FIELD_META.get(sys_key)
                    if not meta:
                        continue
                    ftype = meta["type"]
                    if ftype == "str":
                        val_str = sanitise_string(str(raw_val), sanitize_level=sanitize_level)
                        if sys_key == "tracking_type":
                            val_upper = val_str.upper().strip()
                            if any(k in val_upper for k in ("SERIAL", "IMEI", "CHASSIS")):
                                val_str = "SERIAL"
                            elif val_upper in ("NONE","None", "SIMPLE", "QTY", "NO", "NULL", ""):
                                val_str = None
                        field_values[sys_key] = val_str
                    elif ftype == "decimal":
                        field_values[sys_key] = to_decimal(raw_val)
                    elif ftype == "int":
                        field_values[sys_key] = to_int(raw_val)
                    elif ftype == "bool":
                        field_values[sys_key] = to_bool(raw_val)
                    elif ftype == "fk":
                        fk_cls = FK_MODEL_MAP.get(meta.get("fk_model", ""))
                        if fk_cls and str(raw_val).strip():
                            field_values[sys_key] = resolve_fk(fk_cls, str(raw_val), company, branch, auto_create=auto_create_fk)
                        else:
                            field_values[sys_key] = None

                prod_name = field_values.get("prod_name", "")
                row_result["name"] = prod_name or f"Row {row_num}"
                if not prod_name:
                    row_result["status"]  = "skipped"
                    row_result["message"] = "prod_name is empty — row skipped."
                    skipped_count += 1
                    results.append(row_result)
                    continue

                existing = None
                if update_existing and match_field in field_values and field_values.get(match_field):
                    match_val = field_values[match_field]
                    existing  = Inventory.objects.filter(
                        **{match_field: match_val, "company": company, "branch": branch}
                    ).first()

                if existing and update_existing:
                    for k, v in field_values.items():
                        if v is not None:
                            setattr(existing, k, v)
                    existing.updated_by = str(request.user)
                    existing.save()
                    row_result["status"]  = "updated"
                    row_result["message"] = f"Updated inv_id={existing.inv_id}"
                    updated_count += 1
                else:
                    obj = Inventory(company=company, branch=branch, user=str(request.user))
                    for k, v in field_values.items():
                        setattr(obj, k, v)
                    obj.save()
                    row_result["status"]  = "created"
                    row_result["message"] = f"Created inv_id={obj.inv_id}"
                    created_count += 1

            except Exception as exc:
                logger.exception("Import error at row %d", row_num)
                row_result["status"]  = "error"
                row_result["message"] = str(exc)
                error_count += 1

            results.append(row_result)

    return JsonResponse({
        "ok": True,
        "summary": {
            "created": created_count,
            "updated": updated_count,
            "skipped": skipped_count,
            "errors":  error_count,
            "total":   len(rows),
        },
        "results": results,
    })


@login_required
@require_http_methods(["POST"])
def export_csv(request):
    """POST JSON { fields: [...] } → download CSV."""
    try:
        body = json.loads(request.body)
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    selected_fields = body.get("fields", [])
    active_only     = body.get("active_only", False)
    if not selected_fields:
        return JsonResponse({"ok": False, "error": "No fields selected."}, status=400)

    company, branch = _get_company_branch(request)
    if not company or not branch:
        return JsonResponse({"ok": False, "error": "Could not determine company/branch."}, status=400)

    FK_FIELDS = {
        "brand", "manufacturer", "category", "subcategory",
        "base_uom", "carton_uom", "dzn_uom", "product_location",
    }
    field_label_map = {f["key"]: f["label"] for f in EXPORT_FIELDS}
    headers = [field_label_map.get(f, f) for f in selected_fields]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)

    qs = Inventory.objects.filter(
        company=company, branch=branch, is_deleted=False
    )
    if active_only:
        qs = qs.filter(active=True)

    qs = qs.select_related(
        "brand", "manufacturer", "category", "subcategory",
        "base_uom", "carton_uom", "dzn_uom", "product_location",
    )

    for item in qs.iterator(chunk_size=500):
        row = []
        for fk in selected_fields:
            val = getattr(item, fk, None)
            if fk in FK_FIELDS and val is not None:
                val = getattr(val, "name", str(val))
            row.append("" if val is None else str(val))
        writer.writerow(row)

    csv_bytes = output.getvalue().encode("utf-8-sig")
    response = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = 'attachment; filename="inventory_export.csv"'
    return response


@login_required
@require_http_methods(["GET"])
def download_template(request):
    """Return blank CSV template with all importable field labels."""
    all_keys = [f["key"] for grp in FIELD_GROUPS for f in grp["fields"]]
    labels   = [FIELD_META[k]["label"] for k in all_keys]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(labels)
    writer.writerow(["Sample Product"] + [""] * (len(labels) - 1))
    response = HttpResponse(buf.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = 'attachment; filename="inventory_import_template.csv"'
    return response

