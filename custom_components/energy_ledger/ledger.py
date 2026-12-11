"""Local monthly billing ledger; no Home Assistant or network dependency."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import csv
from io import StringIO
import re
import unicodedata
from uuid import uuid4

KINDS = {"electricity": "kWh", "gas": "m³", "water": "m³"}
GAS_ENERGY_UNIT = "kWh"
GAS_ENERGY_METRIC = "consumption_kwh"
MAX_MONTHS = 120
MAX_IMPORT_RECORDS = MAX_MONTHS * len(KINDS)
MAX_STORED_RECORDS = 10_000
IMPORT_FIELDS = ("kind", "month", "unit", "consumption", "cost")
# Case-insensitive names accepted in Excel and pasted text (see normal_text).
HEADER_ALIASES = {
    "kind": "kind", "tür": "kind", "fatura türü": "kind",
    "month": "month", "period": "month", "dönem": "month", "ay": "month",
    "unit": "unit", "birim": "unit", "tüketim birimi": "unit",
    "consumption": "consumption", "tüketim": "consumption",
    "cost": "cost", "amount": "cost", "tutar": "cost", "tutar (tl)": "cost", "tutar (₺)": "cost",
}
KIND_ALIASES = {
    "electricity": "electricity", "elektrik": "electricity",
    "gas": "gas", "natural gas": "gas", "doğalgaz": "gas", "doğal gaz": "gas",
    "dogalgaz": "gas", "dogal gaz": "gas",
    "water": "water", "su": "water",
}
# Sm³ (standard cubic metre) is how Turkish gas bills print the volume.
UNIT_ALIASES = {"kwh": "kWh", "m3": "m³", "m³": "m³", "sm3": "m³", "sm³": "m³"}
_PERIOD_FORMATS = (re.compile(r"([0-9]{4})-([0-9]{2})"), re.compile(r"([0-9]{4})/([0-9]{1,2})"),
                   re.compile(r"(?P<m>[0-9]{1,2})\.(?P<y>[0-9]{4})"))


def normal_text(text):
    """Fold case the Turkish way enough for headers, kinds and units."""
    return unicodedata.normalize("NFC", text).replace("İ", "i").casefold().strip()


def normal_period(text):
    """Return YYYY-MM for 2026-01, 2026/01 or 01.2026; leave anything else alone."""
    for pattern in _PERIOD_FORMATS:
        if match := pattern.fullmatch(text):
            year, month = (match["y"], match["m"]) if "y" in pattern.groupindex else match.groups()
            return f"{year}-{int(month):02d}" if 1 <= int(month) <= 12 else text
    return text


class ImportRowError(ValueError):
    """An import problem tied to a source row and, if known, a field.

    ``str(err)`` is the form error key (import_cell, import_row, import_header
    or invalid_workbook); ``reason`` is a short code the form explains.
    """

    def __init__(self, code, *, reason=None, row=None, field=None, column=None):
        super().__init__(code)
        self.code, self.reason, self.row = code, reason, row
        self.field, self.column = field, column


class LedgerWriteUnverified(Exception):
    """The ledger file may not hold the confirmed change; memory was not updated.

    Deliberately not an OSError: a Recorder timeout is an OSError subclass and
    must never be reported to the user as an unverified bill write.
    """


_ERROR_FIELDS = {"invalid_period": "month", "invalid_unit": "unit"}


def parse_import(text, now, tz, *, source_rows=None):
    """Parse bounded, explicitly unit-labelled semicolon-separated input.

    The header may use the Turkish or English names in any order. Row errors
    name the line of the pasted text, or ``source_rows[i]`` (the workbook
    row) for the i-th record when the text came from Excel.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 65536:
        raise ValueError("invalid_import")
    try:
        reader = csv.reader(StringIO(text), delimiter=";", strict=True)
        header = [HEADER_ALIASES.get(normal_text(name)) for name in next(reader, None) or []]
        if len(header) != len(IMPORT_FIELDS) or set(header) != set(IMPORT_FIELDS):
            raise ImportRowError("import_header", row=reader.line_num)
        rows = []
        seen = set()
        for fields in reader:
            if not fields or all(not field.strip() for field in fields):
                continue
            line = source_rows[len(rows)] if source_rows is not None else reader.line_num
            if len(fields) != 5:
                raise ImportRowError("import_row", reason="field_count", row=line)
            if len(rows) >= MAX_IMPORT_RECORDS:
                raise ImportRowError("import_row", reason="too_many_rows", row=line)
            named = dict(zip(header, (f.strip() for f in fields), strict=True))
            kind = KIND_ALIASES.get(normal_text(named["kind"]))
            if kind is None:
                raise ImportRowError("import_cell", reason="invalid_kind", row=line, field="kind")
            month = normal_period(named["month"])
            unit = UNIT_ALIASES.get(normal_text(named["unit"]), named["unit"])
            consumption, cost = named["consumption"], named["cost"]
            try:
                row = validate_record(dict(kind=kind, month=month, unit=unit,
                                           consumption=consumption, cost=cost), now, tz)
            except ValueError as err:
                code = str(err)
                if code == "invalid_amount":
                    field = "cost"
                    try:
                        amount(consumption)
                    except ValueError:
                        field = "consumption"
                elif (field := _ERROR_FIELDS.get(code)) is None:
                    raise ImportRowError("import_row", reason=code, row=line) from err
                raise ImportRowError("import_cell", reason=code, row=line, field=field) from err
            key = (kind, month)
            if key in seen:
                raise ImportRowError("import_row", reason="duplicate_record", row=line)
            seen.add(key)
            rows.append(row)
    except csv.Error as err:
        raise ValueError("invalid_import") from err
    if not rows:
        raise ValueError("invalid_import")
    return rows


def merge_records(existing, incoming, now, tz):
    """Validate the entire batch before producing a replacement ledger."""
    if not incoming or len(incoming) > MAX_IMPORT_RECORDS:
        raise ValueError("invalid_import")
    validated = [validate_record(row, now, tz) for row in incoming]
    keys = [(row["kind"], row["month"]) for row in validated]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate_record")
    merged = {(r["kind"], r["month"]): dict(r) for r in existing}
    for key, row in zip(keys, validated):
        if key not in merged or not _equivalent_bill(merged[key], row):
            merged[key] = row
    if len(merged) > MAX_STORED_RECORDS:
        raise ValueError("ledger_full")
    return sorted(merged.values(), key=lambda row: (row["kind"], row["month"]))


def amount(value):
    """Accept decimal input, but never interpret ambiguous thousands separators."""
    if isinstance(value, str):
        if len(value) > 64:
            raise ValueError("invalid_amount")
    elif type(value) is int:
        if not 0 <= value <= 1_000_000_000:
            raise ValueError("invalid_amount")
    elif type(value) not in (float, Decimal):
        raise ValueError("invalid_amount")
    raw = str(value).strip()
    if len(raw) > 32 or not re.fullmatch(r"[0-9]+(?:[.,][0-9]{1,6})?", raw):
        raise ValueError("invalid_amount")
    try:
        result = Decimal(raw.replace(",", "."))
    except InvalidOperation as err:
        raise ValueError("invalid_amount") from err
    if not result.is_finite() or result < 0 or result > Decimal("1000000000"):
        raise ValueError("invalid_amount")
    return result


def row_unit(row):
    """Default historical rows to their originally required unit, never convert."""
    return row.get("unit", KINDS[row["kind"]])


def normalize_unit(kind, unit):
    if unit == "m3":
        unit = "m³"
    if not isinstance(unit, str) or (unit != KINDS[kind] and
            (kind, unit) != ("gas", GAS_ENERGY_UNIT)):
        raise ValueError("invalid_unit")
    return unit


def _record(data):
    """Normalize one untrusted record without applying the entry-date window."""
    if not isinstance(data, dict):
        raise ValueError("invalid_record")
    kind, month = data.get("kind"), data.get("month")
    if (not isinstance(kind, str) or kind not in KINDS or
            not isinstance(month, str) or
            not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month) or month[:4] == "0000"):
        raise ValueError("invalid_period")
    return {"kind": kind, "month": month, "unit": normalize_unit(kind, row_unit(data)),
            "consumption": str(amount(data.get("consumption"))),
            "cost": str(amount(data.get("cost"))), "deleted": False}


def validate_record(data, now, tz):
    row = _record(data)
    month = row["month"]
    start = datetime.fromisoformat(month + "-01").replace(tzinfo=tz)
    local_now = now.astimezone(tz)
    age = (local_now.year - start.year) * 12 + local_now.month - start.month
    if age < 0 or age >= MAX_MONTHS:
        raise ValueError("invalid_period")
    # Hour-based Recorder timestamps require whole-hour UTC alignment.
    offset = start.utcoffset()
    if offset is None or offset.total_seconds() % 3600:
        raise ValueError("unsupported_timezone")
    return row


def validate_timezone(now, tz):
    """Require hourly alignment for every accounting month users can enter."""
    local_now = now.astimezone(tz)
    serial = local_now.year * 12 + local_now.month - 1
    for age in range(MAX_MONTHS):
        value = serial - age
        start = datetime(value // 12, value % 12 + 1, 1, tzinfo=tz)
        offset = start.utcoffset()
        if offset is None or offset.total_seconds() % 3600:
            raise ValueError("unsupported_timezone")


def validate_stored_records(records, *, require_units=False):
    """Validate persisted rows without expiring legitimate historical bills."""
    if not isinstance(records, list) or len(records) > MAX_STORED_RECORDS:
        raise ValueError("invalid_storage")
    result = []
    seen = set()
    for data in records:
        if require_units and (not isinstance(data, dict) or "unit" not in data):
            raise ValueError("invalid_storage")
        row = _record(data)
        key = (row["kind"], row["month"])
        if key in seen:
            raise ValueError("invalid_storage")
        seen.add(key)
        deleted = data.get("deleted", False)
        if not isinstance(deleted, bool):
            raise ValueError("invalid_storage")
        if deleted:
            row.update(consumption="0", cost="0", deleted=True)
        result.append(row)
    return sorted(result, key=lambda item: (item["kind"], item["month"]))


def migrate_storage_data(old_major_version, old_minor_version, data):
    """Validate and migrate an older HA Store payload without losing bills.

    The Store wrapper owns the version envelope. Keep migrations explicit so a
    future release cannot silently reinterpret or discard persisted records.
    """
    if (old_major_version, old_minor_version) not in ((1, 1), (1, 2), (1, 3)):
        raise ValueError("unsupported_storage_version")
    migrated = validate_storage_data(data)
    if any(row["unit"] != KINDS[row["kind"]] for row in migrated["records"]):
        raise ValueError("invalid_storage")
    return migrated


def validate_storage_data(data, *, require_units=False):
    """Validate the entire known payload before a migration or read can proceed."""
    if not isinstance(data, dict) or "records" not in data:
        raise ValueError("invalid_storage")
    migrated = {"records": validate_stored_records(data["records"], require_units=require_units)}
    projection_version = data.get("projection_version")
    if isinstance(projection_version, int) and not isinstance(projection_version, bool):
        migrated["projection_version"] = projection_version
    if "excel_undo" in data:
        try:
            migrated["excel_undo"] = _validate_excel_undo(data["excel_undo"], migrated["records"])
        except ValueError:
            # Never let invalid optional undo metadata hide authoritative bills.
            pass
    return migrated


def _equivalent_bill(left, right):
    return (_key(left) == _key(right) and row_unit(left) == row_unit(right) and
            left["deleted"] == right["deleted"] and
            amount(left["consumption"]) == amount(right["consumption"]) and
            amount(left["cost"]) == amount(right["cost"]))


def _key(row):
    return row["kind"], row["month"]


def _validate_excel_undo(data, rows):
    """Ensure a stored journal is bounded and refers only to still-eligible rows."""
    if not isinstance(data, dict):
        raise ValueError("invalid_storage")
    token, skipped, changes = data.get("token"), data.get("skipped"), data.get("changes")
    if (not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token) or
            type(skipped) is not int or not isinstance(changes, list) or
            not 0 <= skipped <= MAX_IMPORT_RECORDS or
            not 1 <= skipped + len(changes) <= MAX_IMPORT_RECORDS):
        raise ValueError("invalid_storage")
    current = {_key(row): row for row in rows}
    eligible = []
    seen = set()
    for change in changes:
        if not isinstance(change, dict) or "before" not in change:
            raise ValueError("invalid_storage")
        after = validate_stored_records([change.get("after")], require_units=True)[0]
        before = (None if change["before"] is None else
                  validate_stored_records([change["before"]], require_units=True)[0])
        key = _key(after)
        if (after["deleted"] or key in seen or after != current.get(key) or
                (before is not None and (_key(before) != key or before == after))):
            raise ValueError("invalid_storage")
        seen.add(key)
        eligible.append({"before": before, "after": after})
    return {"token": token, "changes": eligible, "skipped": skipped}


def new_excel_undo(existing, updated):
    """Remember changed rows, not every row listed in the workbook."""
    original = {_key(row): row for row in existing}
    changes = [{"before": original.get(_key(row)), "after": row}
               for row in updated if row != original.get(_key(row))]
    return {"token": uuid4().hex, "changes": changes, "skipped": 0}


def invalidate_excel_undo(journal, updated):
    """Permanently drop eligibility on edits, even if a later edit reverses them."""
    if journal is None:
        return None
    current = {_key(row): row for row in updated}
    changes = [change for change in journal["changes"]
               if change["after"] == current.get(_key(change["after"]))]
    skipped = len(journal["changes"]) - len(changes)
    if not skipped:
        return journal
    return {"token": uuid4().hex, "changes": changes, "skipped": journal["skipped"] + skipped}


def restore_excel_undo(rows, journal):
    """Restore previous rows exactly; remove rows that did not exist at all."""
    restored = {_key(row): row for row in rows}
    for change in journal["changes"]:
        key = _key(change["after"])
        if change["before"] is None:
            restored.pop(key)
        else:
            restored[key] = change["before"]
    return sorted(restored.values(), key=_key)


def record_versions(records, keys):
    """Return values covered by an explicit review, not unrelated bill history."""
    requested = dict.fromkeys(keys)
    for row in records:
        key = (row["kind"], row["month"])
        if key in requested:
            requested[key] = (row_unit(row), row["consumption"], row["cost"], row["deleted"])
    return requested


def require_reviewed_versions(records, expected):
    """Refuse a stale confirmation; caller must hold the commit lock."""
    if expected is not None and record_versions(records, expected) != expected:
        raise ValueError("record_changed")


def upsert(records, record):
    """One record per resource/month; a correction replaces, never appends."""
    existing = next((row for row in records if _key(row) == _key(record)), None)
    if existing is not None and _equivalent_bill(existing, record):
        return records
    result = [row for row in records if _key(row) != _key(record)] + [dict(record)]
    if len(result) > MAX_STORED_RECORDS:
        raise ValueError("ledger_full")
    return sorted(result, key=lambda r: (r["kind"], r["month"]))


def remove(records, kind, month):
    """Keep the period as a tombstone so old statistics can be overwritten."""
    match = next((r for r in records if r["kind"] == kind and r["month"] == month), None)
    if match is None:
        raise ValueError("record_not_found")
    return upsert(records, {**match, "consumption": "0", "cost": "0", "deleted": True})


def _cumulative(events, end):
    """Extend a non-empty source series through the latest complete hour."""
    if not events:
        return []
    first = min(events) - timedelta(hours=1)
    points = [first, *(at for at in sorted(events) if at <= end)]
    if end > points[-1]:
        points.append(end)
    values = []
    total = Decimal(0)
    for cursor in points:
        total += events.get(cursor, 0)
        values.append({"start": cursor, "state": float(total), "sum": float(total)})
    return values


def statistics(records, kind, tz, now, *, unit=None):
    """Build sparse registries: usage for one unit, costs for all bills of kind."""
    unit = KINDS[kind] if unit is None else normalize_unit(kind, unit)
    usage, costs = {}, {}
    for row in records:
        if row["kind"] != kind:
            continue
        at = datetime.fromisoformat(row["month"] + "-01").replace(tzinfo=tz)
        at = at.astimezone(timezone.utc)
        if row_unit(row) == unit:
            usage[at] = amount(row["consumption"])
        costs[at] = amount(row["cost"])
    end = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    return _cumulative(usage, end), _cumulative(costs, end)
