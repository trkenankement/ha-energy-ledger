"""Local monthly billing ledger; no Home Assistant or network dependency."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import csv
from io import StringIO
import re

KINDS = {"electricity": "kWh", "gas": "m³", "water": "m³"}
GAS_ENERGY_UNIT = "kWh"
GAS_ENERGY_METRIC = "consumption_kwh"
MAX_MONTHS = 120
MAX_IMPORT_RECORDS = MAX_MONTHS * len(KINDS)
MAX_STORED_RECORDS = 10_000


def parse_import(text, now, tz):
    """Parse bounded, explicitly unit-labelled semicolon-separated input."""
    if not isinstance(text, str) or not text.strip() or len(text) > 65536:
        raise ValueError("invalid_import")
    try:
        reader = csv.reader(StringIO(text), delimiter=";", strict=True)
        if next(reader, None) != ["kind", "month", "unit", "consumption", "cost"]:
            raise ValueError("invalid_import")
        rows = []
        seen = set()
        for fields in reader:
            if not fields or all(not field.strip() for field in fields):
                continue
            if len(fields) != 5 or len(rows) >= MAX_IMPORT_RECORDS:
                raise ValueError("invalid_import")
            kind, month, unit, consumption, cost = (f.strip() for f in fields)
            if kind not in KINDS:
                raise ValueError("invalid_unit")
            row = validate_record(dict(kind=kind, month=month, unit=unit,
                                       consumption=consumption, cost=cost), now, tz)
            key = (kind, month)
            if key in seen:
                raise ValueError("duplicate_record")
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
    merged.update(zip(keys, validated))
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
    return migrated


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
    result = [r for r in records if (r["kind"], r["month"]) !=
              (record["kind"], record["month"])] + [dict(record)]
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
