"""Hilfsfunktionen für Modulrechte auf Basis von Djangos ``Group``/``Permission``.

* Jede Kombination Modul × Aktion ist genau eine ``Permission`` (ContentType ``core.modul``).
* Rechte hängen an Gruppen (Berechtigungsprofilen) oder direkt am Benutzer.
* Wirksam ist die Vereinigung aus direkten Rechten und den Rechten aller Gruppen des Benutzers.
"""
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

from .models import AKTION_CODES, AKTIONEN, RECHT_PRAEFIX, Modul, recht_codename, recht_zerlegen

AKTION_LABEL = dict(AKTIONEN)


def modul_contenttype():
    return ContentType.objects.get_for_model(Modul, for_concrete_model=True)


def permissions_sicherstellen(module=None):
    """Legt für alle (bzw. die übergebenen) Module die fünf Aktions-Permissions an; idempotent."""
    ct = modul_contenttype()
    module = list(module if module is not None else Modul.objects.all())
    vorhanden = set(Permission.objects.filter(content_type=ct, codename__startswith=RECHT_PRAEFIX)
                    .values_list("codename", flat=True))
    neu = [Permission(content_type=ct, codename=recht_codename(m.code, a), name=f"{m.name}: {AKTION_LABEL[a]}")
           for m in module for a in AKTION_CODES if recht_codename(m.code, a) not in vorhanden]
    Permission.objects.bulk_create(neu, ignore_conflicts=True)
    return len(neu)


def modul_permissions(modul_aktionen):
    """{modul_code: [aktionen]} → QuerySet der passenden Permissions."""
    codenamen = [recht_codename(m, a) for m, aktionen in modul_aktionen.items() for a in aktionen]
    return Permission.objects.filter(content_type=modul_contenttype(), codename__in=codenamen)


def als_matrix(permissions):
    """Iterable von Permissions/Codenamen → {modul_code: {aktionen}}."""
    matrix = {}
    for p in permissions:
        teile = recht_zerlegen(p if isinstance(p, str) else p.codename)
        if teile:
            matrix.setdefault(teile[0], set()).add(teile[1])
    return matrix


def modulrechte_von(objekt):
    """Modulrechte, die direkt an einer Gruppe oder einem Benutzer hängen (ohne Vererbung)."""
    if objekt is None or not objekt.pk:
        return {}
    feld = objekt.permissions if hasattr(objekt, "permissions") else objekt.user_permissions
    return als_matrix(feld.filter(codename__startswith=RECHT_PRAEFIX).values_list("codename", flat=True))


def modulrechte_setzen(objekt, matrix):
    """Ersetzt die Modulrechte einer Gruppe/eines Benutzers durch ``matrix``; andere Permissions bleiben."""
    feld = objekt.permissions if hasattr(objekt, "permissions") else objekt.user_permissions
    alt = list(feld.filter(codename__startswith=RECHT_PRAEFIX))
    neu = list(modul_permissions(matrix))
    weg = [p for p in alt if p not in neu]
    dazu = [p for p in neu if p not in alt]
    if weg:
        feld.remove(*weg)
    if dazu:
        feld.add(*dazu)


def matrix_aus_post(post, module, praefix="r"):
    """Liest Checkboxen ``<praefix>_<modul>_<aktion>`` aus einem POST."""
    return {m.code: [a for a in AKTION_CODES if f"{praefix}_{m.code}_{a}" in post] for m in module}


def matrix_zeilen(module, rechte, geerbt=None):
    """Aufbereitung für das Template ``core/_rechte_matrix.html``."""
    geerbt = geerbt or {}
    return [{"modul": m, "zellen": [(a, label, a in rechte.get(m.code, ()), a in geerbt.get(m.code, ()))
                                    for a, label in AKTIONEN]} for m in module]


def effektive_modulrechte(user):
    """Vereinigung direkter und gruppenbasierter Modulrechte (ohne Superuser-/Aktiv-Logik)."""
    qs = (Permission.objects.filter(content_type=modul_contenttype(), codename__startswith=RECHT_PRAEFIX)
          .filter(Q(user=user) | Q(group__user=user)).values_list("codename", flat=True).distinct())
    return als_matrix(qs)
