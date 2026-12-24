from contextlib import contextmanager
from django.db import connection

GATE_KEY=67261015
@contextmanager
def gate(exclusive=False):
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_lock(%s)' if exclusive else 'SELECT pg_advisory_lock_shared(%s)',[GATE_KEY])
    try:yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(%s)' if exclusive else 'SELECT pg_advisory_unlock_shared(%s)',[GATE_KEY])
