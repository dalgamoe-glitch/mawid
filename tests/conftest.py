import pytest

from mawid import db


@pytest.fixture()
def conn():
    c = db.get_conn()
    yield c
    with c.cursor() as cur:
        cur.execute(
            "truncate audit_log, followups, messages, conversations, bookings, "
            "clients, hour_exceptions, business_hours, services, businesses cascade"
        )
    c.commit()
    c.close()
