"""Prozessübergreifende Sperren über PostgreSQL-Advisory-Locks.

Verhindert, dass derselbe Ablauf (z. B. Mailabruf) gleichzeitig vom systemd-Timer bzw. Docker-Dienst und vom
Job-Worker ausgeführt wird. Die Sperre hängt an der Datenbankverbindung (Sitzungsebene) und wird beim Verlassen
des Blocks bzw. spätestens beim Verbindungsabbruch freigegeben – auch wenn der Prozess abstürzt.

    with advisory_sperre("dms_mailabruf") as erhalten:
        if not erhalten:
            return  # läuft bereits woanders
        ...
"""
import zlib
from contextlib import contextmanager

from django.db import connection

# Fester Namensraum (erster Schlüssel), damit ERP-Sperren nicht mit anderen Anwendungen kollidieren
NAMENSRAUM = 0x50594E  # „PYN“


def sperr_schluessel(name):
    """Stabiler 32-Bit-Schlüssel (vorzeichenbehaftet) aus dem Sperrnamen."""
    wert = zlib.crc32(name.encode("utf-8"))
    return wert - 2**32 if wert >= 2**31 else wert


@contextmanager
def advisory_sperre(name):
    """Versucht die Sperre ``name`` ohne Warten zu bekommen; liefert ``True``/``False``."""
    schluessel = sperr_schluessel(name)
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s, %s)", [NAMENSRAUM, schluessel])
        erhalten = cur.fetchone()[0]
    try:
        yield erhalten
    finally:
        if erhalten:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s, %s)", [NAMENSRAUM, schluessel])


def gesperrt(name):
    """``True``, wenn die Sperre gerade von einer anderen Sitzung gehalten wird (nur Diagnose)."""
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = %s AND objid = %s",
                    [NAMENSRAUM, sperr_schluessel(name) & 0xFFFFFFFF])
        return cur.fetchone()[0] > 0
