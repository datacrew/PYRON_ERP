"""Bestellimport: normierte Kanal-Bestellung → Kundenauftrag im Vertrieb.

* Idempotent über (Kanal, externe Bestell-ID): eine bereits übernommene Bestellung erzeugt nie einen zweiten
  Auftrag – auch nicht bei gleichzeitigem Webhook und Abruf (Zeilensperre + Eindeutigkeit in der DB).
* Artikel über die Zuordnung je Kanal (SKU); ohne Zuordnung wird ein aktiver Verkaufsartikel mit gleicher
  Artikelnummer automatisch zugeordnet. Sonst entsteht ein Klärfall, und die Bestellung wartet („In Klärung“);
  nach dem Zuordnen wird sie beim nächsten Lauf (oder per „Erneut verarbeiten“) übernommen.
* Bruttopreise werden je Steuersatz auf netto umgerechnet; Positionsrabatte werden als Rabatt-% übernommen
  (bei Rundungsabweichung als reduzierter Einzelpreis), Versandkosten als Position mit dem Versandartikel des
  Kanals, Marktplatzgebühren werden an der Kanal-Bestellung und in der Auftragsbemerkung dokumentiert.
"""
import logging
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.stammdaten.models import Adresse, Artikel, Geschaeftspartner
from apps.vertrieb import services as vertrieb
from apps.vertrieb.models import Auftrag, VertriebFehler

from .adapter.base import betrag
from .models import Klaerfall, KanalArtikel, KanalBestellung

log = logging.getLogger(__name__)

VERKAUFSARTEN = [Artikel.Art.FERTIGARTIKEL, Artikel.Art.HANDELSWARE]
CENT, VIER = Decimal("0.01"), Decimal("0.0001")
HUNDERT = Decimal(100)

# Ergebnis-Codes von bestellung_verarbeiten()
NEU, VORHANDEN, KLAERUNG, IGNORIERT = "neu", "vorhanden", "klaerung", "ignoriert"


def klaerfall(kanal, art, text, *, referenz="", sku="", kanal_bestellung=None):
    """Legt einen offenen Klärfall an bzw. aktualisiert den vorhandenen gleichen Inhalts (keine Dubletten)."""
    kf, neu = Klaerfall.objects.get_or_create(
        kanal=kanal, art=art, status=Klaerfall.Status.OFFEN, sku=sku[:100], kanal_bestellung=kanal_bestellung,
        referenz=referenz[:100], defaults={"text": text})
    if not neu and kf.text != text:
        kf.text = text
        kf.save(update_fields=["text"])
    return kf, neu


def klaerfaelle_erledigen(qs, benutzer=None):
    return qs.filter(status=Klaerfall.Status.OFFEN).update(
        status=Klaerfall.Status.ERLEDIGT, erledigt_am=timezone.now(),
        erledigt_von=benutzer if benutzer is not None and benutzer.is_authenticated else None)


# ------------------------------------------------------------------ Hilfen

def _netto(wert, satz, brutto):
    return wert / (1 + satz / HUNDERT) if brutto else wert


def position_berechnen(artikel, menge, preis, rabatt, satz, brutto, bezeichnung=""):
    """→ dict für vertrieb.auftrag_anlegen (Einzelpreis netto, Rabatt-%, Steuersatz)."""
    netto = _netto(preis, satz, brutto)
    rabatt_netto = _netto(rabatt, satz, brutto)
    zeile = {"artikel": artikel, "menge": menge, "steuersatz": satz, "rabatt_prozent": Decimal(0)}
    if bezeichnung:
        zeile["bezeichnung"] = bezeichnung[:300]
    einzel = netto.quantize(VIER, ROUND_HALF_UP)
    if rabatt_netto <= 0 or menge * netto <= 0:
        zeile["einzelpreis"] = einzel
        return zeile
    gesamt = menge * netto
    ziel = (gesamt - rabatt_netto).quantize(CENT, ROUND_HALF_UP)
    prozent = (rabatt_netto / gesamt * HUNDERT).quantize(CENT, ROUND_HALF_UP)
    if (menge * einzel * (HUNDERT - prozent) / HUNDERT).quantize(CENT, ROUND_HALF_UP) == ziel and prozent < HUNDERT:
        zeile.update(einzelpreis=einzel, rabatt_prozent=prozent)
    else:  # Rundung passt nicht – Rabatt in den Einzelpreis einrechnen, damit die Summe exakt stimmt
        zeile["einzelpreis"] = ((gesamt - rabatt_netto) / menge).quantize(VIER, ROUND_HALF_UP)
        zeile["bezeichnung"] = (f"{bezeichnung or artikel.bezeichnung} (abzgl. Rabatt "
                                f"{rabatt.quantize(CENT)})")[:300]
    return zeile


def _artikel_finden(kanal, pos):
    """→ (Artikel | None, Klärfall-Art | None, Text)."""
    sku = pos.get("sku") or ""
    if not sku:
        return None, Klaerfall.Art.SKU, f"Position „{pos.get('bezeichnung') or '?'}“ hat keine SKU."
    ka = KanalArtikel.objects.select_related("artikel", "artikel__steuersatz").filter(kanal=kanal, sku=sku).first()
    if ka is None:
        artikel = Artikel.objects.select_related("steuersatz").filter(
            artikelnummer=sku, aktiv=True, art__in=VERKAUFSARTEN).first()
        if artikel is None:
            return None, Klaerfall.Art.SKU, (f"SKU „{sku}“ ({pos.get('bezeichnung') or 'ohne Bezeichnung'}) ist "
                                             f"keinem Artikel zugeordnet.")
        ka, _ = KanalArtikel.objects.get_or_create(kanal=kanal, sku=sku, defaults={
            "artikel": artikel, "listing_id": (pos.get("listing_id") or "")[:100]})
    if not ka.aktiv:
        return None, Klaerfall.Art.SKU, f"Die Zuordnung der SKU „{sku}“ ist deaktiviert."
    if not ka.artikel.aktiv:
        return None, Klaerfall.Art.ARTIKEL, f"Artikel {ka.artikel.artikelnummer} (SKU „{sku}“) ist inaktiv."
    return ka.artikel, None, ""


def _kunde(kanal, k, nummer):
    """Sammelkunde des Kanals oder Kunde per E-Mail bzw. Name+PLZ; sonst neuer (Gast-)Kunde mit Hauptadresse."""
    if kanal.standard_kunde_id:
        return kanal.standard_kunde
    email = (k.get("email") or "").strip()
    if email:
        p = Geschaeftspartner.objects.filter(ist_kunde=True, email__iexact=email).order_by("pk").first()
        if p:
            return p
    elif k.get("name") and k.get("plz"):
        p = Geschaeftspartner.objects.filter(ist_kunde=True, name=k["name"], adressen__plz=k["plz"]).order_by(
            "pk").first()
        if p:
            return p
    p = Geschaeftspartner.objects.create(
        name=(k.get("name") or f"Gastkunde {kanal.name} {nummer}")[:200], ist_kunde=True, email=email,
        telefon=k.get("telefon", ""), zahlungsbedingung=kanal.zahlungsbedingung)
    Adresse.objects.create(partner=p, typ="HAUPT", zusatz=k.get("zusatz", ""), strasse=k.get("strasse", ""),
                           plz=k.get("plz", ""), ort=k.get("ort", ""), land=k.get("land") or "DE")
    return p


def _kopf(kb, daten):
    kb.externe_nummer = (daten.get("nummer") or kb.externe_id)[:100]
    kb.bestellt_am = parse_datetime(daten.get("datum") or "") or kb.bestellt_am
    kb.kunde_name = ((daten.get("lieferadresse") or {}).get("name") or (daten.get("kunde") or {}).get("name")
                     or "")[:200]
    kb.waehrung = (daten.get("waehrung") or "EUR")[:3]
    kb.summe_brutto = betrag(daten.get("summe"), None)
    kb.versandkosten = betrag(daten.get("versandkosten"))
    kb.rabatt = sum((betrag(p.get("rabatt")) for p in daten.get("positionen") or []), Decimal(0))
    kb.gebuehren = betrag(daten.get("gebuehren"), None)
    kb.daten = daten


# ------------------------------------------------------------------ Import

def bestellung_verarbeiten(kanal, daten):
    """Verarbeitet eine normierte Bestellung → (KanalBestellung, Ergebniscode, Klärfälle-Anzahl)."""
    externe_id = str(daten["externe_id"])[:100]
    with transaction.atomic():
        kb, _ = KanalBestellung.objects.select_for_update().get_or_create(kanal=kanal, externe_id=externe_id)
        if kb.auftrag_id:
            if daten.get("storniert") and not kb.daten.get("storniert"):
                kb.daten = {**kb.daten, "storniert": True}
                kb.save(update_fields=["daten", "aktualisiert_am"])
                klaerfall(kanal, Klaerfall.Art.STORNO, f"Bestellung {kb.externe_nummer} wurde im Kanal storniert – "
                          f"Auftrag {kb.auftrag.nummer} bitte prüfen und ggf. stornieren.",
                          referenz=kb.externe_nummer, kanal_bestellung=kb)
                return kb, VORHANDEN, 1
            return kb, VORHANDEN, 0
        _kopf(kb, daten)
        if daten.get("storniert") or daten.get("ueberspringen"):
            kb.status = KanalBestellung.Status.IGNORIERT
            kb.meldung = "Im Kanal storniert." if daten.get("storniert") else daten["ueberspringen"]
            kb.save()
            return kb, IGNORIERT, 0
        kb.status = KanalBestellung.Status.KLAERUNG
        kb.save()
        brutto = bool(daten.get("preise_brutto", kanal.preise_brutto))
        faelle, positionen = [], []
        for pos in daten.get("positionen") or []:
            artikel, art, text = _artikel_finden(kanal, pos)
            menge = betrag(pos.get("menge"))
            if artikel is None:
                faelle.append((art, text, pos.get("sku") or ""))
                continue
            if menge <= 0:
                faelle.append((Klaerfall.Art.DATEN, f"SKU „{pos.get('sku')}“: Menge {menge} ist ungültig.", ""))
                continue
            satz = betrag(pos.get("steuersatz"), None)
            positionen.append(position_berechnen(
                artikel, menge, betrag(pos.get("preis")), betrag(pos.get("rabatt")),
                artikel.steuersatz.satz if satz is None else satz, brutto, pos.get("bezeichnung") or ""))
        if not daten.get("positionen"):
            faelle.append((Klaerfall.Art.DATEN, "Die Bestellung enthält keine Positionen.", ""))
        versand = betrag(daten.get("versandkosten"))
        if versand > 0:
            va = kanal.versandartikel
            if va is None or not va.aktiv:
                faelle.append((Klaerfall.Art.VERSAND, f"Versandkosten {versand} {kb.waehrung}, aber am Kanal ist kein "
                                                      f"(aktiver) Artikel für Versandkosten hinterlegt.", ""))
            else:
                satz = betrag(daten.get("versand_steuersatz"), None)
                positionen.append(position_berechnen(va, Decimal(1), versand, Decimal(0),
                                                     va.steuersatz.satz if satz is None else satz, brutto,
                                                     "Versandkosten"))
        if kb.waehrung != "EUR":
            faelle.append((Klaerfall.Art.DATEN, f"Währung {kb.waehrung} wird nicht automatisch übernommen "
                                                f"(Aufträge werden in EUR geführt).", ""))
        if faelle:
            aktuell = [klaerfall(kanal, art, text, referenz=kb.externe_nummer, sku=sku, kanal_bestellung=kb)[0].pk
                       for art, text, sku in faelle]
            # inzwischen behobene Klärfälle früherer Versuche schließen
            klaerfaelle_erledigen(kb.klaerfaelle.exclude(pk__in=aktuell).exclude(art=Klaerfall.Art.STORNO))
            kb.meldung = " ".join(t for _, t, _ in faelle)[:2000]
            kb.save(update_fields=["meldung", "aktualisiert_am"])
            return kb, KLAERUNG, len(faelle)

        kunde = daten.get("kunde") or {}
        partner = _kunde(kanal, kunde, kb.externe_nummer)
        bemerkung = [f"{kanal.get_typ_display()} – Kanal „{kanal.name}“, Bestellung {kb.externe_nummer}."]
        if kb.gebuehren is not None:
            bemerkung.append(f"Marktplatzgebühren: {kb.gebuehren:.2f} {kb.waehrung}.")
        if daten.get("bemerkung"):
            bemerkung.append(f"Hinweis des Käufers: {daten['bemerkung']}")
        felder = {"ihre_referenz": kb.externe_nummer[:100], "bemerkung": " ".join(bemerkung),
                  "zahlungsbedingung": kanal.zahlungsbedingung}
        la = daten.get("lieferadresse")
        if la and la.get("plz") and (kanal.standard_kunde_id or any(
                (la.get(f) or "") != (kunde.get(f) or "") for f in ("name", "strasse", "plz", "ort", "land"))):
            felder.update(liefer_name=la.get("name", "")[:200], liefer_strasse=" ".join(
                x for x in (la.get("strasse"), la.get("zusatz")) if x)[:200], liefer_plz=la["plz"][:10],
                liefer_ort=la.get("ort", "")[:100], liefer_land=(la.get("land") or "DE")[:2])
        auftrag = vertrieb.auftrag_anlegen(partner, positionen, None, quelle=Auftrag.Quelle.MARKTPLATZ, **felder)
        kb.auftrag, kb.status, kb.meldung = auftrag, KanalBestellung.Status.IMPORTIERT, ""
        kb.save()
        klaerfaelle_erledigen(kb.klaerfaelle.exclude(art=Klaerfall.Art.STORNO))
    if kanal.auto_bestaetigen:
        try:
            vertrieb.auftrag_bestaetigen(auftrag)
        except VertriebFehler as exc:
            kb.meldung = f"Auftrag angelegt, Bestätigung fehlgeschlagen: {exc}"
            kb.save(update_fields=["meldung", "aktualisiert_am"])
    return kb, NEU, 0


def klaerungen_wiederholen(kanal, nur=None):
    """Verarbeitet wartende Bestellungen („In Klärung“) aus den gespeicherten Daten erneut → Liste der Ergebnisse."""
    qs = KanalBestellung.objects.filter(kanal=kanal, status=KanalBestellung.Status.KLAERUNG, auftrag__isnull=True)
    if nur is not None:
        qs = qs.filter(pk__in=nur)
    return [bestellung_verarbeiten(kanal, kb.daten) for kb in qs.order_by("pk") if kb.daten.get("externe_id")]
