import os

import psycopg2
import psycopg2.extras

DEFAULT_DSN = "postgresql://mawid:mawid@localhost:5432/mawid_test"


def get_conn():
    dsn = os.environ.get("DATABASE_URL", DEFAULT_DSN)
    return psycopg2.connect(dsn)
