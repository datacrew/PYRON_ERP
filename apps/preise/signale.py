"""Preisprotokoll (P5 E5): Jede Anlage, Änderung und Löschung von Preisen, Rabatten und Gruppenzuordnungen wird –
egal ob über Oberfläche, Admin, API oder Import – mit Vorher/Nachher und Benutzer protokolliert."""
from decimal import Decimal

from django.db.models.signals import post_delete, post_save, pre_save

from apps.core.middleware import aktueller_benutzer

from .models import (ArtikelgruppeZuordnung, KundengruppeZuordnung, Preisliste, Preislistenposition,
                     Preisprotokoll, Rabattregel)


def _modelle():
    from apps.vertrieb.models import Kundenpreis

    return (Preisliste, Preislistenposition, Rabattregel, KundengruppeZuordnung, ArtikelgruppeZuordnung, Kundenpreis)


def _werte(obj):
    erg = {}
    for f in obj._meta.concrete_fields:
        if f.primary_key:
            continue
        w = getattr(obj, f.attname)
        if f.get_internal_type() == "DecimalField" and w is not None:
            w = f"{Decimal(str(w)).normalize():f}"
        elif hasattr(w, "isoformat"):
            w = w.isoformat()
        erg[f.name] = w
    return erg


def _benutzer():
    u = aktueller_benutzer()
    return u if u is not None and getattr(u, "is_authenticated", False) and u.pk else None


def protokollieren(aktion, obj, alt=None, neu=None):
    Preisprotokoll.objects.create(aktion=aktion, objekt=obj._meta.verbose_name[:40], objekt_id=obj.pk,
                                  bezug=str(obj)[:200], alt=alt or {}, neu=neu or {}, benutzer=_benutzer())


def _vorher(sender, instance, **kwargs):
    if kwargs.get("raw"):
        return
    instance._preis_vorher = None
    if instance.pk:
        alt = sender.objects.filter(pk=instance.pk).first()
        instance._preis_vorher = _werte(alt) if alt else None


def _nachher(sender, instance, created, **kwargs):
    if kwargs.get("raw"):
        return
    neu = _werte(instance)
    alt = getattr(instance, "_preis_vorher", None)
    if created or alt is None:
        protokollieren(Preisprotokoll.Aktion.ANGELEGT, instance, neu=neu)
    elif alt != neu:
        protokollieren(Preisprotokoll.Aktion.GEAENDERT, instance, alt=alt, neu=neu)


def _geloescht(sender, instance, **kwargs):
    protokollieren(Preisprotokoll.Aktion.GELOESCHT, instance, alt=_werte(instance))


def verbinden():
    for m in _modelle():
        pre_save.connect(_vorher, sender=m, dispatch_uid=f"preise_vorher_{m._meta.label}")
        post_save.connect(_nachher, sender=m, dispatch_uid=f"preise_nachher_{m._meta.label}")
        post_delete.connect(_geloescht, sender=m, dispatch_uid=f"preise_geloescht_{m._meta.label}")
