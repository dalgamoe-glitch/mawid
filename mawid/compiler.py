"""Sync a Business File into the compiled catalog tables (§6).

parse -> validate -> [one transaction: upsert businesses/services/hours/
exceptions, store knowledge_md + sha256] -> commit -> change report.

Any validation error raises before the transaction opens: the DB is never
touched, old data keeps serving. `ValidationError` propagates to the caller.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
from pathlib import Path

import psycopg2.extras

from . import hours as hours_mod
from .parser import parse_business_file
from .validator import ValidationError, validate

WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]


@dataclasses.dataclass
class SyncReport:
    slug: str
    warnings: list[str] = dataclasses.field(default_factory=list)
    services_added: list[str] = dataclasses.field(default_factory=list)
    services_updated: list[str] = dataclasses.field(default_factory=list)
    services_reactivated: list[str] = dataclasses.field(default_factory=list)
    services_deactivated: list[str] = dataclasses.field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"synced '{self.slug}'"]
        if self.services_added:
            out.append(f"  + services added: {', '.join(self.services_added)}")
        if self.services_updated:
            out.append(f"  ~ services updated: {', '.join(self.services_updated)}")
        if self.services_reactivated:
            out.append(f"  ~ services reactivated: {', '.join(self.services_reactivated)}")
        if self.services_deactivated:
            out.append(
                f"  - services deactivated (removed from file, kept for history): "
                f"{', '.join(self.services_deactivated)}"
            )
        for w in self.warnings:
            out.append(f"  ⚠ {w}")
        if len(out) == 1:
            out.append("  (no changes)")
        return out


def sync_file(path: Path, conn) -> SyncReport:
    text = Path(path).read_text(encoding="utf-8")
    data, body = parse_business_file(text)
    warnings = validate(data, body)  # raises ValidationError -- DB untouched on failure
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()

    report = SyncReport(slug=data["slug"], warnings=list(warnings))
    with conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            business_id = _upsert_business(cur, data, body, sha256)
            _sync_services(cur, business_id, data.get("services", []), report)
            weekly = _sync_hours(cur, business_id, data.get("hours") or {})
            exceptions = _sync_exceptions(cur, business_id, data.get("exceptions") or [])
            _check_bookings_outside_hours(cur, business_id, weekly, exceptions, data["timezone"], report)
    return report


def _upsert_business(cur, data: dict, body: str, sha256: str) -> str:
    # NOTE: the file's `wa_display_number` has no matching column in the §7
    # schema (`businesses.wa_number`/`phone_number_id` are explicitly set
    # later, at WhatsApp onboarding, not compiled from the file) — validated
    # for format but intentionally not persisted here. See sync report gaps.
    cur.execute(
        """
        insert into businesses (
            slug, name, name_ar, vertical, owner_wa,
            phone_public, timezone, slot_granularity_min, min_lead_min,
            max_horizon_days, reminder_24h, reminder_2h, knowledge_md,
            source_sha256, synced_at
        ) values (
            %(slug)s, %(name)s, %(name_ar)s, %(vertical)s,
            %(owner_wa)s, %(phone_public)s, %(timezone)s, %(slot_granularity_min)s,
            %(min_lead_min)s, %(max_horizon_days)s, %(reminder_24h)s, %(reminder_2h)s,
            %(knowledge_md)s, %(sha256)s, now()
        )
        on conflict (slug) do update set
            name = excluded.name, name_ar = excluded.name_ar, vertical = excluded.vertical,
            owner_wa = excluded.owner_wa,
            phone_public = excluded.phone_public, timezone = excluded.timezone,
            slot_granularity_min = excluded.slot_granularity_min, min_lead_min = excluded.min_lead_min,
            max_horizon_days = excluded.max_horizon_days, reminder_24h = excluded.reminder_24h,
            reminder_2h = excluded.reminder_2h, knowledge_md = excluded.knowledge_md,
            source_sha256 = excluded.source_sha256, synced_at = now()
        returning id
        """,
        {
            "slug": data["slug"],
            "name": data["name"],
            "name_ar": data["name_ar"],
            "vertical": data["vertical"],
            "owner_wa": data["owner_wa"],
            "phone_public": data.get("phone_public"),
            "timezone": data["timezone"],
            "slot_granularity_min": data.get("slot_granularity_min", 30),
            "min_lead_min": data.get("min_lead_min", 60),
            "max_horizon_days": data.get("max_horizon_days", 30),
            "reminder_24h": data.get("reminder_24h", True),
            "reminder_2h": data.get("reminder_2h", True),
            "knowledge_md": body,
            "sha256": sha256,
        },
    )
    return cur.fetchone()["id"]


def _norm_price(p):
    return None if p is None else float(p)


def _sync_services(cur, business_id, services: list[dict], report: SyncReport) -> None:
    cur.execute(
        "select key, name, name_ar, duration_min, price_jod, bookable, active "
        "from services where business_id = %s",
        (business_id,),
    )
    existing = {row["key"]: row for row in cur.fetchall()}

    file_keys = set()
    for svc in services:
        key = svc["key"]
        file_keys.add(key)
        bookable = svc.get("bookable", True)
        duration_min = svc.get("duration_min") if bookable else svc.get("duration_min", 5)
        price = svc.get("price_jod")
        prev = existing.get(key)

        cur.execute(
            """
            insert into services (business_id, key, name, name_ar, duration_min, price_jod, bookable, active)
            values (%s, %s, %s, %s, %s, %s, %s, true)
            on conflict (business_id, key) do update set
                name = excluded.name, name_ar = excluded.name_ar,
                duration_min = excluded.duration_min, price_jod = excluded.price_jod,
                bookable = excluded.bookable, active = true
            """,
            (business_id, key, svc["name"], svc["name_ar"], duration_min, price, bookable),
        )

        if prev is None:
            report.services_added.append(key)
            continue

        if not prev["active"]:
            report.services_reactivated.append(key)
        duration_changed = prev["duration_min"] != duration_min
        changed = (
            prev["name"] != svc["name"]
            or prev["name_ar"] != svc["name_ar"]
            or _norm_price(prev["price_jod"]) != _norm_price(price)
            or prev["bookable"] != bookable
        )
        if duration_changed:
            _check_duration_change(cur, business_id, key, duration_min, report)
        if changed or duration_changed:
            report.services_updated.append(key)

    removed_keys = set(existing) - file_keys
    for key in removed_keys:
        if not existing[key]["active"]:
            continue  # already inactive from a previous sync, nothing new to report
        cur.execute("update services set active = false where business_id = %s and key = %s", (business_id, key))
        report.services_deactivated.append(key)
        cur.execute(
            """
            select count(*) as n from bookings b
            join services s on s.id = b.service_id
            where s.business_id = %s and s.key = %s and b.status = 'confirmed' and b.slot_start > now()
            """,
            (business_id, key),
        )
        n = cur.fetchone()["n"]
        if n:
            report.warnings.append(
                f"service '{key}' removed but has {n} future confirmed booking(s) — "
                f"kept as inactive (new bookings blocked), staff must decide what to tell those clients"
            )

    newly_added = file_keys - existing.keys()
    if removed_keys and newly_added:
        report.warnings.append(
            f"possible key rename: removed {sorted(removed_keys)} and added {sorted(newly_added)} "
            f"in the same sync — if you renamed a service's `key`, undo it and rename `name` instead; "
            f"bookings stay attached to the old key, `key` must never change after go-live"
        )


def _check_duration_change(cur, business_id, key: str, new_duration_min: int, report: SyncReport) -> None:
    cur.execute(
        """
        select s.key as service_key, b.slot_start,
               lead(b.slot_start) over (order by b.slot_start) as next_start
        from bookings b
        join services s on s.id = b.service_id
        where b.business_id = %s and b.status = 'confirmed' and b.slot_start > now()
        order by b.slot_start
        """,
        (business_id,),
    )
    overlaps = 0
    for row in cur.fetchall():
        if row["service_key"] != key or row["next_start"] is None:
            continue
        new_end = row["slot_start"] + dt.timedelta(minutes=new_duration_min)
        if new_end > row["next_start"]:
            overlaps += 1
    if overlaps:
        report.warnings.append(
            f"service '{key}' duration changed to {new_duration_min}min — {overlaps} future booking(s) "
            f"now overlap the next appointment under the new duration (existing bookings keep their "
            f"original end time; this only affects new slot generation)"
        )


def _sync_hours(cur, business_id, hours: dict) -> dict[int, list[tuple[dt.time, dt.time]]]:
    cur.execute("delete from business_hours where business_id = %s", (business_id,))
    new: dict[int, list[tuple[dt.time, dt.time]]] = {}
    for day, ranges in hours.items():
        wd = WEEKDAYS.index(day)
        for r in ranges:
            start_s, end_s = r.split("-")
            start = dt.datetime.strptime(start_s, "%H:%M").time()
            end = dt.datetime.strptime(end_s, "%H:%M").time()
            cur.execute(
                "insert into business_hours (business_id, weekday, open_time, close_time) values (%s,%s,%s,%s)",
                (business_id, wd, start, end),
            )
            new.setdefault(wd, []).append((start, end))
    return new


def _sync_exceptions(cur, business_id, exceptions: list[dict]) -> dict[dt.date, dict]:
    cur.execute("delete from hour_exceptions where business_id = %s", (business_id,))
    new: dict[dt.date, dict] = {}
    for exc in exceptions:
        raw_date = exc["date"]
        d = raw_date if isinstance(raw_date, dt.date) else dt.date.fromisoformat(raw_date)
        closed = bool(exc.get("closed"))
        open_ranges: list[tuple[dt.time, dt.time]] = []
        open_time = close_time = None
        if not closed:
            for r in exc["open"]:
                start_s, end_s = r.split("-")
                open_ranges.append(
                    (dt.datetime.strptime(start_s, "%H:%M").time(), dt.datetime.strptime(end_s, "%H:%M").time())
                )
            open_time, close_time = open_ranges[0]  # validator guarantees at most one range
        cur.execute(
            "insert into hour_exceptions (business_id, on_date, closed, open_time, close_time, reason_ar) "
            "values (%s,%s,%s,%s,%s,%s)",
            (business_id, d, closed, open_time, close_time, exc.get("reason_ar")),
        )
        new[d] = {"closed": closed, "open": open_ranges}
    return new


def _check_bookings_outside_hours(cur, business_id, weekly, exceptions, tz_name: str, report: SyncReport) -> None:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(tz_name)
    cur.execute(
        """
        select b.slot_start, b.slot_end, s.key as service_key
        from bookings b join services s on s.id = b.service_id
        where b.business_id = %s and b.status = 'confirmed' and b.slot_start > now()
        """,
        (business_id,),
    )
    bad = []
    for row in cur.fetchall():
        local_start = row["slot_start"].astimezone(tz)
        local_end = row["slot_end"].astimezone(tz)
        windows = hours_mod.effective_windows(weekly, exceptions, local_start.date())
        fits = any(local_start.time() >= w[0] and local_end.time() <= w[1] for w in windows)
        if not fits:
            bad.append(f"{row['service_key']} @ {local_start.isoformat()}")
    if bad:
        shown = ", ".join(bad[:5]) + (" …" if len(bad) > 5 else "")
        report.warnings.append(
            f"{len(bad)} future confirmed booking(s) now fall outside opening hours after this sync "
            f"(hours shrunk or an exception was added) — staff must decide whether to contact these "
            f"clients: {shown}"
        )
