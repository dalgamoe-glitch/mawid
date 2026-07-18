import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg2.extras
import pytest
import yaml

from mawid.compiler import sync_file
from mawid.validator import ValidationError

EXAMPLE = Path(__file__).parent.parent / "businesses" / "city-dental.md"
TZ = ZoneInfo("Asia/Amman")


def make_file(tmp_path, data: dict, body: str = "# About\ntest business") -> Path:
    front_matter = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    text = f"---\n{front_matter}---\n{body}\n"
    p = tmp_path / f"{data['slug']}.md"
    p.write_text(text, encoding="utf-8")
    return p


def minimal_data(slug: str, **overrides) -> dict:
    data = {
        "slug": slug,
        "name": "Sync Test Biz",
        "name_ar": "بزنس اختبار",
        "vertical": "clinic",
        "timezone": "Asia/Amman",
        "owner_wa": "+962790000000",
        "hours": {"sun": ["09:00-17:00"], "mon": ["09:00-17:00"]},
        "services": [
            {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30, "price_jod": 10}
        ],
    }
    data.update(overrides)
    return data


def fetch_business(cur, slug):
    cur.execute("select * from businesses where slug = %s", (slug,))
    return cur.fetchone()


def fetch_services(cur, business_id):
    cur.execute("select * from services where business_id = %s order by key", (business_id,))
    return cur.fetchall()


def insert_booking(cur, business_id, service_key, slot_start: dt.datetime, duration_min: int, wa="+962791111111"):
    cur.execute(
        "insert into clients (business_id, wa_number) values (%s, %s) "
        "on conflict (business_id, wa_number) do update set wa_number = excluded.wa_number returning id",
        (business_id, wa),
    )
    client_id = cur.fetchone()["id"]
    cur.execute("select id from services where business_id = %s and key = %s", (business_id, service_key))
    service_id = cur.fetchone()["id"]
    slot_end = slot_start + dt.timedelta(minutes=duration_min)
    cur.execute(
        "insert into bookings (business_id, client_id, service_id, slot_start, slot_end) "
        "values (%s, %s, %s, %s, %s) returning id",
        (business_id, client_id, service_id, slot_start, slot_end),
    )
    return cur.fetchone()["id"]


def future(days=10, hour=10, minute=0):
    d = dt.datetime.now(TZ).date() + dt.timedelta(days=days)
    return dt.datetime.combine(d, dt.time(hour, minute), tzinfo=TZ)


# ---------------------------------------------------------------- basics --

def test_sync_the_spec_example_file(conn):
    report = sync_file(EXAMPLE, conn)
    assert report.warnings == []
    assert sorted(report.services_added) == ["braces-consult", "checkup", "cleaning", "filling", "whitening"]

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "city-dental")
        assert biz["name_ar"] == "عيادة سيتي لطب الأسنان"
        assert "# About" in biz["knowledge_md"]
        assert biz["source_sha256"]

        services = fetch_services(cur, biz["id"])
        assert len(services) == 5
        assert all(s["active"] for s in services)

        cur.execute("select count(*) as n from business_hours where business_id = %s", (biz["id"],))
        assert cur.fetchone()["n"] == 10  # 4*2 (sun-wed) + 1 (thu) + 0 (fri) + 1 (sat)

        cur.execute("select count(*) as n from hour_exceptions where business_id = %s", (biz["id"],))
        assert cur.fetchone()["n"] == 2


def test_sync_is_idempotent(tmp_path, conn):
    f = make_file(tmp_path, minimal_data("idem-test"))
    r1 = sync_file(f, conn)
    assert r1.services_added == ["checkup"]

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz1 = fetch_business(cur, "idem-test")
        svc1 = fetch_services(cur, biz1["id"])[0]

    r2 = sync_file(f, conn)
    assert r2.services_added == []
    assert r2.services_updated == []
    assert r2.services_deactivated == []
    assert r2.warnings == []

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz2 = fetch_business(cur, "idem-test")
        svc2 = fetch_services(cur, biz2["id"])[0]
    assert biz1["id"] == biz2["id"]
    assert svc1["id"] == svc2["id"]


def test_bad_file_aborts_transaction_leaves_old_data_live(tmp_path, conn):
    good = make_file(tmp_path, minimal_data("abort-test"))
    sync_file(good, conn)

    bad_data = minimal_data("abort-test", name="Renamed Biz")
    del bad_data["owner_wa"]
    bad = make_file(tmp_path, bad_data)
    with pytest.raises(ValidationError):
        sync_file(bad, conn)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "abort-test")
    assert biz["name"] == "Sync Test Biz"  # old data, unchanged by the failed sync


def test_bad_file_never_opens_a_transaction(tmp_path, conn):
    bad_data = minimal_data("never-created")
    del bad_data["owner_wa"]
    bad = make_file(tmp_path, bad_data)
    with pytest.raises(ValidationError):
        sync_file(bad, conn)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        assert fetch_business(cur, "never-created") is None


# ------------------------------------------------------- change reports --

def test_removed_service_with_future_booking_deactivated_not_deleted(tmp_path, conn):
    data = minimal_data(
        "remove-svc-test",
        services=[
            {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30},
            {"key": "cleaning", "name": "Cleaning", "name_ar": "تنظيف", "duration_min": 45},
        ],
    )
    f1 = make_file(tmp_path, data)
    sync_file(f1, conn)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "remove-svc-test")
        insert_booking(cur, biz["id"], "cleaning", future(), 45)
    conn.commit()

    data2 = minimal_data(
        "remove-svc-test",
        services=[{"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30}],
    )
    f2 = make_file(tmp_path, data2)
    report = sync_file(f2, conn)

    assert report.services_deactivated == ["cleaning"]
    assert any("cleaning" in w and "future confirmed booking" in w for w in report.warnings)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "remove-svc-test")
        services = {s["key"]: s for s in fetch_services(cur, biz["id"])}
    assert "cleaning" in services  # row kept, not deleted
    assert services["cleaning"]["active"] is False


def test_key_rename_produces_loud_warning(tmp_path, conn):
    f1 = make_file(tmp_path, minimal_data("rename-test", services=[
        {"key": "svc-a", "name": "Service A", "name_ar": "أ", "duration_min": 30}
    ]))
    sync_file(f1, conn)

    f2 = make_file(tmp_path, minimal_data("rename-test", services=[
        {"key": "svc-b", "name": "Service A", "name_ar": "أ", "duration_min": 30}
    ]))
    report = sync_file(f2, conn)

    assert "svc-a" in report.services_deactivated
    assert "svc-b" in report.services_added
    assert any("possible key rename" in w for w in report.warnings)


def test_duration_change_flags_overlap_with_next_booking(tmp_path, conn):
    data = minimal_data("dur-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30}
    ])
    f1 = make_file(tmp_path, data)
    sync_file(f1, conn)

    slot1 = future(hour=10, minute=0)
    slot2 = future(hour=10, minute=30)  # back-to-back under the old 30min duration
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "dur-test")
        insert_booking(cur, biz["id"], "checkup", slot1, 30, wa="+962792222222")
        insert_booking(cur, biz["id"], "checkup", slot2, 30, wa="+962793333333")
    conn.commit()

    data2 = minimal_data("dur-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 45}
    ])
    f2 = make_file(tmp_path, data2)
    report = sync_file(f2, conn)

    assert any("duration changed" in w and "overlap" in w for w in report.warnings)


def test_shrunk_hours_flags_future_bookings_now_outside_hours(tmp_path, conn):
    data = minimal_data("shrink-test", hours={"sun": ["09:00-19:00"], "mon": ["09:00-19:00"]})
    f1 = make_file(tmp_path, data)
    sync_file(f1, conn)

    # book at 18:00 -- inside the wide hours, will fall outside the shrunk hours below.
    d = dt.datetime.now(TZ).date()
    days_ahead = (6 - d.weekday()) % 7 or 7  # a future Sunday (python weekday: Sunday=6)
    sunday = d + dt.timedelta(days=days_ahead)
    slot = dt.datetime.combine(sunday, dt.time(18, 0), tzinfo=TZ)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        biz = fetch_business(cur, "shrink-test")
        insert_booking(cur, biz["id"], "checkup", slot, 30)
    conn.commit()

    data2 = minimal_data("shrink-test", hours={"sun": ["09:00-13:00"], "mon": ["09:00-13:00"]})
    f2 = make_file(tmp_path, data2)
    report = sync_file(f2, conn)

    assert any("outside opening hours" in w for w in report.warnings)


def test_reactivated_service_reported(tmp_path, conn):
    f_with = make_file(tmp_path, minimal_data("reactivate-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30}
    ]))
    sync_file(f_with, conn)

    f_without = make_file(tmp_path, minimal_data("reactivate-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30},
        {"key": "extra", "name": "Extra", "name_ar": "اضافي", "duration_min": 20},
    ]))
    sync_file(f_without, conn)
    f_removed_again = make_file(tmp_path, minimal_data("reactivate-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30}
    ]))
    sync_file(f_removed_again, conn)  # 'extra' now deactivated

    f_back = make_file(tmp_path, minimal_data("reactivate-test", services=[
        {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30},
        {"key": "extra", "name": "Extra", "name_ar": "اضافي", "duration_min": 20},
    ]))
    report = sync_file(f_back, conn)
    assert report.services_reactivated == ["extra"]
