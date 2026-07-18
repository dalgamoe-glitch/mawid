"""Validate a parsed Business File against the §5/§6 rules.

Collects ALL errors before failing — a bad file must fail loudly with every
problem at once, not one-at-a-time. `validate()` raises ValidationError on
any error; the caller must not touch the DB if it raises.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
VERTICALS = {"clinic", "barber", "salon", "repair", "other"}

TOP_LEVEL_KEYS = {
    "slug", "name", "name_ar", "vertical", "timezone", "wa_display_number",
    "owner_wa", "phone_public", "slot_granularity_min", "min_lead_min",
    "max_horizon_days", "reminder_24h", "reminder_2h", "hours", "exceptions",
    "services",
}
REQUIRED_TOP_LEVEL = {"slug", "name", "name_ar", "vertical", "timezone", "owner_wa", "hours", "services"}

SERVICE_KEYS = {"key", "name", "name_ar", "duration_min", "price_jod", "bookable"}
REQUIRED_SERVICE_KEYS = {"key", "name", "name_ar"}

EXCEPTION_KEYS = {"date", "closed", "open", "reason_ar"}

SLUG_RE = re.compile(r"^[a-z0-9-]+$")
KEY_RE = re.compile(r"^[a-z0-9-]+$")
E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
RANGE_RE = re.compile(r"^([0-2]\d:[0-5]\d)-([0-2]\d:[0-5]\d)$")

KNOWLEDGE_MD_WARN_CHARS = 4000
KNOWLEDGE_MD_MAX_CHARS = 6000


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _suggest(key: str, valid: set[str]) -> str:
    match = difflib.get_close_matches(key, valid, n=1, cutoff=0.6)
    return f" (did you mean '{match[0]}'?)" if match else ""


def _check_unknown_keys(d: dict, valid: set[str], where: str, errors: list[str]) -> None:
    for k in d:
        if k not in valid:
            errors.append(f"{where}: unknown key '{k}'{_suggest(str(k), valid)}")


def _parse_time_range(s, where: str, errors: list[str]) -> tuple[dt.time, dt.time] | None:
    m = RANGE_RE.match(s.strip()) if isinstance(s, str) else None
    if not m:
        errors.append(f"{where}: '{s}' is not a valid 'HH:MM-HH:MM' range")
        return None
    start = dt.datetime.strptime(m.group(1), "%H:%M").time()
    end = dt.datetime.strptime(m.group(2), "%H:%M").time()
    if start >= end:
        errors.append(f"{where}: range '{s}' start must be before end")
        return None
    return start, end


def _check_no_overlap(ranges: list[tuple[dt.time, dt.time]], where: str, errors: list[str]) -> None:
    ordered = sorted(ranges)
    for (s1, e1), (s2, e2) in zip(ordered, ordered[1:]):
        if s2 < e1:
            errors.append(f"{where}: ranges overlap ({s1}-{e1} and {s2}-{e2})")


def validate(data: dict, body: str = "") -> list[str]:
    """Raise ValidationError(errors) if invalid. Returns a list of non-fatal warnings."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        raise ValidationError(["front matter must be a mapping"])

    _check_unknown_keys(data, TOP_LEVEL_KEYS, "front matter", errors)
    for key in REQUIRED_TOP_LEVEL:
        if key not in data or data[key] in (None, ""):
            errors.append(f"front matter: missing required key '{key}'")

    slug = data.get("slug")
    if isinstance(slug, str) and not SLUG_RE.match(slug):
        errors.append(f"slug: '{slug}' must match [a-z0-9-]+")

    vertical = data.get("vertical")
    if vertical is not None and vertical not in VERTICALS:
        errors.append(f"vertical: '{vertical}' must be one of {sorted(VERTICALS)}")

    tz = data.get("timezone")
    if isinstance(tz, str):
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            errors.append(f"timezone: '{tz}' is not a valid IANA timezone")

    for field in ("owner_wa", "wa_display_number"):
        val = data.get(field)
        if val is not None and not E164_RE.match(str(val)):
            errors.append(f"{field}: '{val}' must be E.164 (e.g. +962790000001)")

    gran = data.get("slot_granularity_min")
    if gran is not None and (not isinstance(gran, int) or gran <= 0 or 60 % gran != 0):
        errors.append(f"slot_granularity_min: {gran} must be a positive integer dividing 60")

    lead = data.get("min_lead_min")
    if lead is not None and (not isinstance(lead, int) or lead < 0):
        errors.append(f"min_lead_min: {lead} must be a non-negative integer")

    horizon = data.get("max_horizon_days")
    if horizon is not None and (not isinstance(horizon, int) or horizon <= 0):
        errors.append(f"max_horizon_days: {horizon} must be a positive integer")

    for field in ("reminder_24h", "reminder_2h"):
        val = data.get(field)
        if val is not None and not isinstance(val, bool):
            errors.append(f"{field}: must be true/false")

    _validate_hours(data.get("hours"), errors)
    _validate_exceptions(data.get("exceptions"), errors)
    _validate_services(data.get("services"), errors)

    if len(body) > KNOWLEDGE_MD_MAX_CHARS:
        errors.append(
            f"knowledge body: {len(body)} chars exceeds the {KNOWLEDGE_MD_MAX_CHARS}-char cap "
            f"(split into a second file section at onboarding)"
        )
    elif len(body) > KNOWLEDGE_MD_WARN_CHARS:
        warnings.append(f"knowledge body is {len(body)} chars (warn threshold {KNOWLEDGE_MD_WARN_CHARS})")

    if errors:
        raise ValidationError(errors)
    return warnings


def _validate_hours(hours, errors: list[str]) -> None:
    if hours is None:
        return
    if not isinstance(hours, dict):
        errors.append("hours: must be a mapping of weekday -> list of ranges")
        return
    for day, ranges in hours.items():
        if day not in WEEKDAYS:
            errors.append(f"hours: unknown weekday '{day}'{_suggest(str(day), set(WEEKDAYS))}")
            continue
        if not isinstance(ranges, list):
            errors.append(f"hours.{day}: must be a list of 'HH:MM-HH:MM' ranges")
            continue
        parsed = []
        for r in ranges:
            p = _parse_time_range(r, f"hours.{day}", errors)
            if p:
                parsed.append(p)
        _check_no_overlap(parsed, f"hours.{day}", errors)


def _validate_exceptions(exceptions, errors: list[str]) -> None:
    if exceptions is None:
        return
    if not isinstance(exceptions, list):
        errors.append("exceptions: must be a list")
        return
    seen_dates = set()
    for i, exc in enumerate(exceptions):
        where = f"exceptions[{i}]"
        if not isinstance(exc, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        _check_unknown_keys(exc, EXCEPTION_KEYS, where, errors)
        raw_date = exc.get("date")
        parsed_date = None
        if raw_date is None:
            errors.append(f"{where}: missing required key 'date'")
        elif isinstance(raw_date, dt.date):
            parsed_date = raw_date
        elif isinstance(raw_date, str):
            try:
                parsed_date = dt.date.fromisoformat(raw_date)
            except ValueError:
                errors.append(f"{where}: 'date' must be a valid ISO date (YYYY-MM-DD)")
        else:
            errors.append(f"{where}: 'date' must be a valid ISO date (YYYY-MM-DD)")

        if parsed_date is not None:
            if parsed_date in seen_dates:
                errors.append(f"{where}: duplicate exception date {parsed_date}")
            else:
                seen_dates.add(parsed_date)

        has_closed = bool(exc.get("closed"))
        has_open = "open" in exc and exc.get("open") is not None
        if has_closed and has_open:
            errors.append(f"{where}: use either 'closed: true' or 'open', not both")
        elif not has_closed and not has_open:
            errors.append(f"{where}: must set either 'closed: true' or 'open'")
        elif has_open:
            if not isinstance(exc["open"], list):
                errors.append(f"{where}.open: must be a list of 'HH:MM-HH:MM' ranges")
            else:
                parsed = []
                for r in exc["open"]:
                    p = _parse_time_range(r, f"{where}.open", errors)
                    if p:
                        parsed.append(p)
                _check_no_overlap(parsed, f"{where}.open", errors)
                if len(parsed) > 1:
                    # hour_exceptions has one open_time/close_time pair per row —
                    # split-shift exception days aren't representable, unlike weekly hours.
                    errors.append(
                        f"{where}.open: only one range per exception date is supported "
                        f"(hour_exceptions stores a single open/close pair); got {len(parsed)}"
                    )


def _validate_services(services, errors: list[str]) -> None:
    if services is None:
        return
    if not isinstance(services, list) or not services:
        errors.append("services: must be a non-empty list")
        return
    seen_keys: dict[str, int] = {}
    any_bookable = False
    for i, svc in enumerate(services):
        where = f"services[{i}]"
        if not isinstance(svc, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        _check_unknown_keys(svc, SERVICE_KEYS, where, errors)
        for req in REQUIRED_SERVICE_KEYS:
            if not svc.get(req):
                errors.append(f"{where}: missing required key '{req}'")

        key = svc.get("key")
        if isinstance(key, str):
            if not KEY_RE.match(key):
                errors.append(f"{where}.key: '{key}' must match [a-z0-9-]+")
            if key in seen_keys:
                errors.append(f"{where}.key: duplicate key '{key}' (also services[{seen_keys[key]}])")
            else:
                seen_keys[key] = i

        bookable = svc.get("bookable", True)
        if not isinstance(bookable, bool):
            errors.append(f"{where}.bookable: must be true/false")
            bookable = True
        if bookable:
            any_bookable = True
            dur = svc.get("duration_min")
            if dur is None:
                errors.append(f"{where}: duration_min is required for bookable services")
            elif not isinstance(dur, int) or dur < 5:
                errors.append(f"{where}.duration_min: {dur} must be an integer >= 5")

        price = svc.get("price_jod")
        if price is not None and (not isinstance(price, (int, float)) or isinstance(price, bool) or price < 0):
            errors.append(f"{where}.price_jod: {price} must be a non-negative number or null")

    if not any_bookable:
        errors.append("services: at least one bookable service is required")
