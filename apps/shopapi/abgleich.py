"""Bestandsabgleich und Versandmeldungen an die Verkaufskanäle.

Gemeldeter Bestand je Artikel = frei verfügbarer Bestand (Bestandsart FREI; nur Lagerort des Kanals, falls
gesetzt) − Reservierungen (offene Liefermengen aller offenen Kundenaufträge) − Sicherheitspuffer des Kanals,
abgerundet auf ganze Stück, mindestens 0.
"""
import logging
from decimal import ROUND_FLOOR, Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from apps.lager.models import Bestand, Bestandsart
from apps.vertrieb.models import Auftrag, AuftragPosition

from .models import KanalArtikel, Versandmeldung

log = logging.getLogger(__name__)
NULL = Decimal(0)


def verfuegbare_mengen(kanal, artikel_ids):
    """→ {artikel_id: gemeldete Menge (Decimal, ganzzahlig ≥ 0)}."""
    artikel_ids = list(set(artikel_ids))
    frei_qs = Bestand.objects.filter(artikel_id__in=artikel_ids, bestandsart=Bestandsart.FREI)
    if kanal.lagerort_id:
        frei_qs = frei_qs.filter(lagerort_id=kanal.lagerort_id)
    frei = dict(frei_qs.values("artikel_id").annotate(s=Sum("menge")).values_list("artikel_id", "s"))
    reserviert = dict(
        AuftragPosition.objects.filter(artikel_id__in=artikel_ids, auftrag__status__in=Auftrag.OFFENE_STATI,
                                       menge__gt=F("menge_geliefert"))
        .values("artikel_id").annotate(s=Sum(F("menge") - F("menge_geliefert"))).values_list("artikel_id", "s"))
    puffer = kanal.bestand_puffer or NULL
    return {a: max((frei.get(a) or NULL) - (reserviert.get(a) or NULL) - puffer, NULL).to_integral_value(ROUND_FLOOR)
            for a in artikel_ids}


def bestand_eintraege(kanal, voll=False):
    """Zu meldende Zuordnungen → [(KanalArtikel, Menge)]; ohne ``voll`` nur geänderte bzw. zuletzt fehlerhafte."""
    zuordnungen = list(KanalArtikel.objects.select_related("artikel").filter(
        kanal=kanal, aktiv=True, bestand_melden=True, artikel__aktiv=True).order_by("sku"))
    mengen = verfuegbare_mengen(kanal, [ka.artikel_id for ka in zuordnungen])
    return [(ka, mengen[ka.artikel_id]) for ka in zuordnungen
            if voll or ka.bestand_fehler or ka.letzter_bestand is None or ka.letzter_bestand != mengen[ka.artikel_id]]


def bestand_ergebnis_speichern(eintraege, ergebnis):
    """Schreibt Rückmeldungen je SKU an die Zuordnungen → (ok, fehler: [(KanalArtikel, Text)])."""
    jetzt, ok, fehler = timezone.now(), 0, []
    for ka, menge in eintraege:
        text = ergebnis.get(ka.sku, "Keine Rückmeldung des Kanals.")
        felder = {"listing_id": ka.listing_id}
        if text is None:
            felder.update(letzter_bestand=menge, bestand_gemeldet_am=jetzt, bestand_fehler="")
            ok += 1
        else:
            felder["bestand_fehler"] = str(text)[:500]
            fehler.append((ka, str(text)))
        KanalArtikel.objects.filter(pk=ka.pk).update(**felder)
    return ok, fehler


# ------------------------------------------------------------------ Versand

def versandmeldung_anlegen(lieferung):
    """Legt zur gebuchten Lieferung eines Kanal-Auftrags die Versandmeldung an → Versandmeldung | None."""
    from .models import KanalBestellung

    kb = KanalBestellung.objects.select_related("kanal").filter(auftrag_id=lieferung.auftrag_id).first()
    if kb is None or not kb.kanal.versand_melden:
        return None
    vm, neu = Versandmeldung.objects.get_or_create(lieferung=lieferung, defaults={
        "kanal_bestellung": kb, "versanddienstleister": kb.kanal.versanddienstleister,
        "status": Versandmeldung.Status.BEREIT if kb.kanal.versand_ohne_tracking else Versandmeldung.Status.WARTET})
    if neu and vm.status == Versandmeldung.Status.BEREIT:
        versand_job_einreihen(kb.kanal)
    return vm


def tracking_erfassen(vm, trackingnummer, dienstleister="", benutzer=None):
    """Trackingnummer zur Versandmeldung speichern und Meldung einreihen."""
    trackingnummer = (trackingnummer or "").strip()
    if vm.status == Versandmeldung.Status.GEMELDET:
        raise ValueError("Die Versandmeldung wurde bereits an den Kanal übertragen.")
    if not trackingnummer and not vm.kanal_bestellung.kanal.versand_ohne_tracking:
        raise ValueError("Bitte eine Trackingnummer angeben.")
    vm.trackingnummer = trackingnummer[:100]
    vm.versanddienstleister = (dienstleister or vm.versanddienstleister or "").strip()[:50]
    vm.status, vm.versuche, vm.fehler = Versandmeldung.Status.BEREIT, 0, ""
    vm.save(update_fields=["trackingnummer", "versanddienstleister", "status", "versuche", "fehler"])
    versand_job_einreihen(vm.kanal_bestellung.kanal, benutzer)
    return vm


def versand_job_einreihen(kanal, benutzer=None):
    from apps.jobs import queue

    def _einreihen():
        queue.einreihen("shopapi.versand", {"kanal": kanal.pk}, titel=f"Versandmeldung {kanal.name}",
                        benutzer=benutzer, eindeutig=f"shopapi:versand:{kanal.pk}", prioritaet=60)

    transaction.on_commit(_einreihen)


def offene_versandmeldungen(kanal):
    return (Versandmeldung.objects.select_related("kanal_bestellung", "lieferung")
            .filter(kanal_bestellung__kanal=kanal, status=Versandmeldung.Status.BEREIT).order_by("pk"))
