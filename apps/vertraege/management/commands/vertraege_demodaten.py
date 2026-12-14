"""Demo-Daten für die Vertragsverwaltung (P5 E9; nur Test-/Vorführsysteme, nach erp_demodaten).
Mehrfach ausführbar: legt nur an, was noch fehlt (Erkennung über die Bezeichnung).

* Wartungsvertrag (Lieferant), aktiv, automatische Verlängerung – Kündigungsfrist läuft in Kürze ab.
* Rahmenvertrag (Kunde), aktiv, feste Laufzeit – endet in ca. zwei Monaten.
* Mietvertrag Lagerhalle (sonstiger Vertragspartner), unbefristet mit Mindestlaufzeit, Wiedervorlage.
* Softwarelizenz (Lieferant), gekündigt zum Laufzeitende.
* Versicherungsvertrag (Lieferant) im Entwurf – wartet auf Freigabe."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.stammdaten.models import Geschaeftspartner
from apps.vertraege import services
from apps.vertraege.models import Vertrag, Vertragsart, VertragFehler


def _benutzer(*namen):
    User = get_user_model()
    for name in namen:
        u = User.objects.filter(username=name, is_active=True).first()
        if u:
            return u
    return User.objects.filter(is_superuser=True).order_by("pk").first()


class Command(BaseCommand):
    help = ("Legt Demo-Daten für die Vertragsverwaltung an: Kunden-, Lieferanten- und sonstige Verträge in "
            "verschiedenen Status mit anstehenden Fristen.")

    @transaction.atomic
    def handle(self, *args, **opts):
        heute = timezone.localdate()
        benutzer = _benutzer("einkauf", "verwaltung", "admin")
        verantwortlich = _benutzer("einkauf", "admin")
        arten = {a.code: a for a in Vertragsart.objects.all()}
        kunde = Geschaeftspartner.objects.filter(ist_kunde=True).order_by("pk").first()
        lieferanten = list(Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("pk")[:3])
        if not arten or not lieferanten or kunde is None:
            self.stdout.write(self.style.WARNING(
                "Keine Vertragsarten oder Geschäftspartner gefunden – zuerst erp_grunddaten und erp_demodaten "
                "ausführen."))
            return
        lief = lambda i: lieferanten[min(i, len(lieferanten) - 1)]  # noqa: E731
        art = lambda code: arten.get(code) or next(iter(arten.values()))  # noqa: E731
        angelegt = 0

        def neu(titel, **felder):
            nonlocal angelegt
            if Vertrag.objects.filter(titel=titel).exists():
                return None
            angelegt += 1
            return services.vertrag_anlegen(benutzer=benutzer, titel=titel, verantwortlich=verantwortlich, **felder)

        try:
            # 1) Wartungsvertrag: Erstlaufzeit 24 Monate, verlängert sich jährlich, 3 Monate zum Laufzeitende –
            #    Ende so gewählt, dass der letzte Kündigungstag in ca. 3 Wochen liegt.
            ende = services.monate_addieren(heute + timedelta(days=21), 3)
            v = neu("Wartung CNC-Bearbeitungszentren", typ="LIEFERANT", art=art("WARTUNG"), partner=lief(0),
                    referenz="WV-2024-117", beschreibung="Zwei Inspektionen pro Jahr, Reaktionszeit 24 h.",
                    beginn=services.monate_addieren(ende, -24) + timedelta(days=1), ende=ende, laufzeit_monate=24,
                    kuendigungsfrist_wert=3, kuendigungsfrist_einheit="MONATE",
                    automatische_verlaengerung=True, verlaengerung_monate=12, wert=D("1450.00"),
                    zahlungsrhythmus="QUARTAL", erinnerung_tage=30)
            if v:
                services.freigeben(v, benutzer)

            # 2) Rahmenvertrag Kunde: feste Laufzeit, endet in ca. 60 Tagen
            v = neu("Rahmenvertrag Lagerböcke 2026", typ="KUNDE", art=art("RAHMEN"), partner=kunde,
                    referenz="RV-K-2026-03", beschreibung="Abrufmenge 2.400 Stück p. a., Preisbindung 12 Monate.",
                    beginn=heute - timedelta(days=305), ende=heute + timedelta(days=60), kuendigungsfrist_wert=1,
                    kuendigungsfrist_einheit="MONATE", kuendigung_ausrichtung="MONATSENDE", wert=D("86400.00"),
                    zahlungsrhythmus="JAEHRLICH", erinnerung_tage=60)
            if v:
                services.freigeben(v, benutzer)

            # 3) Mietvertrag (vertraulich, Gruppe „Leitung“): unbefristet, Mindestlaufzeit 60 Monate,
            #    Kündigung 6 Monate zum Quartalsende
            v = neu("Miete Außenlager Halle 3", typ="SONSTIG", art=art("MIETE"), partner_text="Gewerbepark Süd GmbH",
                    beginn=services.monate_addieren(heute, -52).replace(day=1), mindestlaufzeit_monate=60,
                    kuendigungsfrist_wert=6, kuendigungsfrist_einheit="MONATE",
                    kuendigung_ausrichtung="QUARTALSENDE", wert=D("3200.00"), zahlungsrhythmus="MONATLICH",
                    wiedervorlage=heute + timedelta(days=10), wiedervorlage_text="Indexanpassung Miete prüfen",
                    erinnerung_tage=60, vertraulich=True,
                    gruppen=list(Group.objects.filter(name="Leitung")))
            if v:
                services.freigeben(v, benutzer)

            # 4) Softwarelizenz: gekündigt zum Laufzeitende
            ende = services.monate_addieren(heute, 4)
            v = neu("Lizenz CAD-Arbeitsplätze", typ="LIEFERANT", art=art("LIZENZ"), partner=lief(1),
                    beginn=services.monate_addieren(ende, -12) + timedelta(days=1), ende=ende, laufzeit_monate=12,
                    kuendigungsfrist_wert=1, kuendigungsfrist_einheit="MONATE", automatische_verlaengerung=True,
                    verlaengerung_monate=12, wert=D("5400.00"), zahlungsrhythmus="JAEHRLICH")
            if v:
                services.freigeben(v, benutzer)
                services.kuendigen(v, am=heute - timedelta(days=3), grund="Umstieg auf anderes CAD-System",
                                   benutzer=benutzer)

            # 5) Versicherung im Entwurf
            neu("Betriebshaftpflicht-Versicherung", typ="LIEFERANT", art=art("VERSICHERUNG"), partner=lief(2),
                beginn=services.monate_addieren(heute, 1).replace(day=1), laufzeit_monate=12,
                kuendigungsfrist_wert=3, kuendigungsfrist_einheit="MONATE", automatische_verlaengerung=True,
                verlaengerung_monate=12, wert=D("7800.00"), zahlungsrhythmus="JAEHRLICH")
        except VertragFehler as exc:
            self.stdout.write(self.style.ERROR(f"Demodaten Verträge: {exc}"))
            raise

        self.stdout.write(self.style.SUCCESS(
            f"Demodaten Verträge bereit: {angelegt} Vertrag/Verträge neu, {Vertrag.objects.count()} insgesamt."))
