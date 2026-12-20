"""Cache-Invalidierung der Kennzahlenbibliothek.

Gecachte Kennzahl-Ergebnisse (nur bei ``berechnen(..., cache=True)``) liegen unter
``erp:kz:kennzahlen:v<version>:…``. Jede Änderung an Daten der Quell-Apps erhöht die Version – ältere Einträge
werden damit sofort ungültig und laufen per Zeitablauf aus. Es werden nur abgeleitete Kennzahlwerte gecacht,
keine GoBD-relevanten Daten (Belege, Buchungen, Lagerbewegungen, Dokumente).
"""
from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.core.cache import PRAEFIX_KENNZAHLEN

VERSION = PRAEFIX_KENNZAHLEN + "kennzahlen:version"

#: App-Labels, deren Daten in die Kennzahlen einfließen
QUELL_APPS = {"produktion"}


def cache_version():
    v = cache.get(VERSION)
    if v is None:
        v = 1
        cache.add(VERSION, v, None)
        v = cache.get(VERSION, v)
    return v


def _erhoehen():
    try:
        cache.incr(VERSION)
    except ValueError:
        cache.set(VERSION, 2, None)


def invalidieren():
    """Alle gecachten Kennzahl-Ergebnisse ungültig machen – sofort und erneut nach dem Commit."""
    _erhoehen()
    transaction.on_commit(_erhoehen)


@receiver(post_save, dispatch_uid="kennzahlen_cache_save")
@receiver(post_delete, dispatch_uid="kennzahlen_cache_delete")
def _quelle_geaendert(sender, raw=False, **kwargs):
    if not raw and sender._meta.app_label in QUELL_APPS:
        invalidieren()
