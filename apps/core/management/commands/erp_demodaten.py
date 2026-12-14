"""Demodaten für Test und Präsentation (idempotent). NICHT im Produktivsystem ausführen!

Demo-Zugänge (Passwort für alle Fachbenutzer: Demo!2026, Administrator: Admin!2026):
admin, einkauf, vertrieb, produktion, meister, terminal, lager, buchhaltung, leitung, gast, betriebsrat
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.core.models import Rolle

BENUTZER = [
    # Benutzername, Vorname, Nachname, Berechtigungsprofil (Gruppe), Superuser
    ("admin", "Anna", "Admin", "Administrator", True),
    ("einkauf", "Erik", "Einkäufer", "Sachbearbeiter Einkauf", False),
    ("vertrieb", "Vera", "Vertrieb", "Vertrieb", False),
    ("produktion", "Paul", "Produktion", "Produktion", False),
    ("meister", "Martin", "Meister", "Fertigungsleitung", False),
    ("terminal", "Stempel", "Terminal", "Terminal", False),
    ("lager", "Lars", "Lager", "Lagerist", False),
    ("buchhaltung", "Berta", "Buchhaltung", "Buchhaltung", False),
    ("leitung", "Lena", "Leitung", "Leitung", False),
    ("gast", "Gerd", "Gast", "Nur Lesen", False),
    ("betriebsrat", "Bettina", "Rat", "Betriebsrat", False),
]
ADMIN_PASSWORT = "Admin!2026"
DEMO_PASSWORT = "Demo!2026"
# Fester Demo-Token für den Shop „Musterwerk B2B-Shop“ (im Echtbetrieb im Admin/UI neu erzeugen!)
DEMO_SHOP_TOKEN = "shop_demo_musterwerk_2026"

ARTIKEL = [
    # Nr, Bezeichnung, Art, Einheit, Charge, EK, VK
    ("R-1000", "Stahlblech DC01 1,5 mm", "ROHSTOFF", "kg", True, "1.15", "0"),
    ("R-1010", "Rundstahl C45 Ø 20 mm", "ROHSTOFF", "m", True, "4.80", "0"),
    ("R-1020", "Sechskantschraube M8×20 DIN 933 verzinkt", "ROHSTOFF", "Stk", False, "0.06", "0"),
    ("H-2000", "Blechzuschnitt 200×300 mm", "HALBZEUG", "Stk", False, "0", "0"),
    ("H-2010", "Welle gedreht Ø 18 mm, L = 250 mm", "HALBZEUG", "Stk", False, "0", "0"),
    ("W-3000", "Stanzwerkzeug ST-01 Lagerbock", "WERKZEUG", "Stk", False, "8500", "0"),
    ("B-3100", "Schweißdraht G3Si1 Ø 1,0 mm", "BETRIEBSMITTEL", "kg", True, "3.20", "0"),
    ("F-5000", "Lagerbock LB-200", "FERTIGARTIKEL", "Stk", False, "0", "48.50"),
    ("F-5010", "Antriebseinheit AE-1", "FERTIGARTIKEL", "Stk", False, "0", "189.00"),
]

PARTNER = [
    # Name, Kunde, Lieferant, USt-ID, Straße, PLZ, Ort, Zahlungsbedingung
    ("Müller Maschinenbau GmbH", True, False, "DE811234567", "Hauptstraße 5", "73728", "Esslingen", "10S2_30N"),
    ("Autoteile Weber AG", True, False, "DE298765432", "Leopoldstraße 120", "80804", "München", "30N"),
    ("Stahlhandel Schmidt GmbH", False, True, "DE119876543", "Hafenstraße 40", "47119", "Duisburg", "30N"),
    ("Normteile Becker KG", False, True, "", "Schraubenweg 3", "74653", "Künzelsau", "14N"),
]


class Command(BaseCommand):
    help = "Legt Demodaten an (Benutzer, Artikel, Partner, Stücklisten, Arbeitsplan, Beispielbelege)."

    def handle(self, *args, **options):
        call_command("erp_grunddaten")
        with transaction.atomic():
            self._benutzer()
            artikel = self._artikel()
            partner = self._partner()
            self._stuecklisten(artikel)
        self._fibu(partner)
        self._sepa(partner)
        self._belege(artikel, partner)
        self._lager(artikel, partner)
        self._einkauf(artikel, partner)
        self._produktion(artikel)
        self._fibu_nach(partner)
        self._vertrieb(artikel, partner)
        self._lieferantenkatalog(artikel)
        self._anlagen(partner)
        self._projekte(partner)
        self._workflows()
        self._zeiterfassung()
        self._intercompany()
        self._sicherheit()
        self.stdout.write(self.style.SUCCESS(
            f"Demodaten bereit. Logins: admin / {ADMIN_PASSWORT}; einkauf, vertrieb, produktion, meister, terminal, lager, "
            f"buchhaltung, leitung, gast, betriebsrat / {DEMO_PASSWORT}"))

    def _benutzer(self):
        User = get_user_model()
        for name, vor, nach, rolle, superuser in BENUTZER:
            user, angelegt = User.objects.get_or_create(username=name, defaults={
                "first_name": vor, "last_name": nach, "email": f"{name}@musterwerk.example",
                "is_superuser": superuser, "is_staff": superuser})
            if angelegt:
                user.set_password(ADMIN_PASSWORT if superuser else DEMO_PASSWORT)
                user.save()
            Rolle.objects.get(name=rolle).benutzer.add(user)

    def _sicherheit(self):
        """P5 E10: Sicherheitsrichtlinie mit Standardwerten anlegen und einmalig im Sicherheitsprotokoll vermerken.

        Demo-Benutzer bekommen bewusst kein Authenticator-Gerät (Anmeldung ohne Handy möglich). Für admin,
        buchhaltung und leitung gilt die 2FA-Pflicht; die Übergangsfrist beginnt mit der ersten Anmeldung."""
        from apps.core import sicherheit
        from apps.core.models_sicherheit import Sicherheitsprotokoll

        obj = sicherheit.richtlinie_objekt()
        if not Sicherheitsprotokoll.objects.filter(ereignis=sicherheit.E.RICHTLINIE).exists():
            gruppen = ", ".join(obj.zwei_faktor_gruppen.order_by("name").values_list("name", flat=True)) or "–"
            sicherheit.protokollieren(sicherheit.E.RICHTLINIE, weg="Demodaten",
                                      text=f"Standardrichtlinie: Passwort ≥ {obj.passwort_min_laenge} Zeichen, "
                                           f"Sperre nach {obj.sperre_fehlversuche} Fehlversuchen, 2FA-Pflicht für "
                                           f"{gruppen} (Frist {obj.zwei_faktor_frist_tage} Tage)")
        self.stdout.write("Sicherheit: Richtlinie bereit; 2FA-Pflicht für admin, buchhaltung, leitung "
                          f"(Frist {obj.zwei_faktor_frist_tage} Tage ab erster Anmeldung).")

    def _artikel(self):
        from apps.stammdaten.models import Artikel, Einheit, Steuersatz

        ust19 = Steuersatz.objects.get(code="UST19")
        ergebnis = {}
        for nr, bez, art, einheit, charge, ek, vk in ARTIKEL:
            ergebnis[nr], _ = Artikel.objects.get_or_create(artikelnummer=nr, defaults={
                "bezeichnung": bez, "art": art, "einheit": Einheit.objects.get(code=einheit),
                "chargenpflicht": charge, "steuersatz": ust19, "einkaufspreis": Decimal(ek),
                "verkaufspreis": Decimal(vk)})
        return ergebnis

    def _partner(self):
        from apps.stammdaten.models import Adresse, Ansprechpartner, Geschaeftspartner, Zahlungsbedingung

        ergebnis = {}
        for name, kunde, lieferant, ustid, strasse, plz, ort, zb in PARTNER:
            p = Geschaeftspartner.objects.filter(name=name).first()
            if not p:
                p = Geschaeftspartner.objects.create(
                    name=name, ist_kunde=kunde, ist_lieferant=lieferant, ust_id=ustid,
                    zahlungsbedingung=Zahlungsbedingung.objects.get(code=zb),
                    email=f"info@{name.split()[0].lower()}.example")
                Adresse.objects.create(partner=p, typ="HAUPT", strasse=strasse, plz=plz, ort=ort)
                Ansprechpartner.objects.create(partner=p, anrede="Frau", vorname="Sabine", nachname="Beispiel",
                                               funktion="Einkauf" if kunde else "Vertrieb")
            ergebnis[name] = p
        return ergebnis

    def _stuecklisten(self, a):
        from apps.stammdaten.models import Arbeitsgang, Arbeitsplan, Stueckliste, StuecklistenPosition

        struktur = {
            "H-2000": ("Zuschnitt", [("R-1000", "0.720")]),
            "H-2010": ("Welle", [("R-1010", "0.260")]),
            "F-5000": ("Lagerbock komplett", [("H-2000", "2"), ("R-1020", "4")]),
            "F-5010": ("Antriebseinheit", [("F-5000", "1"), ("H-2010", "1"), ("R-1020", "2")]),
        }
        for nr, (bez, positionen) in struktur.items():
            sl, angelegt = Stueckliste.objects.get_or_create(artikel=a[nr], version=1, defaults={"bezeichnung": bez})
            if angelegt:
                for i, (komp, menge) in enumerate(positionen, start=1):
                    StuecklistenPosition.objects.create(stueckliste=sl, position=i * 10, komponente=a[komp],
                                                        menge=Decimal(menge))
        self._arbeitsplaene(a)

    def _arbeitsplaene(self, a):
        """Arbeitsplätze und Arbeitspläne (Fertigartikel + Halbzeuge). Bestehende Pläne werden nur angepasst,
        solange es noch keine Fertigungsaufträge gibt."""
        from apps.produktion.models import Fertigungsauftrag
        from apps.stammdaten.models import Arbeitsgang, Arbeitsplan, Arbeitsplatz, Lohnart

        plaetze = {}
        for code, bez, art, kst, satz in [
            ("TS-2", "Tafelschere TS-2", "MASCHINE", "4100", "45.00"),
            ("EP-63", "Exzenterpresse EP-63", "MASCHINE", "4200", "65.00"),
            ("SP-1", "Schweißplatz SP-1", "HAND", "4300", "38.00"),
            ("MP-3", "Montageplatz MP-3", "HAND", "4400", "25.00"),
            ("DR-1", "CNC-Drehmaschine DR-1", "MASCHINE", "4500", "55.00"),
            ("EG-1", "Entgratplatz EG-1", "HAND", "4100", "22.00"),
        ]:
            ap, _ = Arbeitsplatz.objects.get_or_create(code=code, defaults={"bezeichnung": bez})
            if not ap.stundensatz:
                ap.bezeichnung, ap.art, ap.kostenstelle, ap.stundensatz = bez, art, kst, Decimal(satz)
                ap.save()
            plaetze[code] = ap
        if Fertigungsauftrag.objects.exists():
            return
        A, Z = Lohnart.AKKORD, Lohnart.ZEITLOHN
        plaene = {
            "F-5000": ("Standardfertigung", [
                (10, "Bereitstellen & Ausrichten", "MP-3", "5", "0.30", "LG4", A),
                (20, "Stanzen (Werkzeug W-3000)", "EP-63", "30", "0.35", "LG5", A),
                (30, "Schweißen", "SP-1", "10", "2.50", "LG5", A),
                (40, "Montage & Prüfung", "MP-3", "5", "1.20", "LG6", Z)]),
            "H-2000": ("Zuschnitt", [
                (10, "Zuschneiden", "TS-2", "10", "0.40", "LG4", A),
                (20, "Entgraten", "EG-1", "0", "0.25", "LG4", A)]),
            "H-2010": ("Welle drehen", [
                (10, "Drehen", "DR-1", "20", "3.00", "LG6", A),
                (20, "Maßprüfung", "MP-3", "0", "0.50", "LG6", Z)]),
            "F-5010": ("Endmontage", [
                (10, "Endmontage", "MP-3", "15", "6.00", "LG5", A)]),
        }
        for nr, (bez, gaenge) in plaene.items():
            plan, _ = Arbeitsplan.objects.get_or_create(artikel=a[nr], version=1, defaults={"bezeichnung": bez})
            plan.arbeitsgaenge.exclude(position__in=[g[0] for g in gaenge]).delete()
            for pos, gbez, platz, ruest, stueck, lg, lohnart in gaenge:
                Arbeitsgang.objects.update_or_create(arbeitsplan=plan, position=pos, defaults={
                    "bezeichnung": gbez, "arbeitsplatz": plaetze[platz], "ruestzeit_min": Decimal(ruest),
                    "stueckzeit_min": Decimal(stueck), "lohngruppe": lg, "lohnart": lohnart})

    def _belege(self, a, p):
        from apps.belege import services
        from apps.belege.models import Beleg, BelegPosition

        if Beleg.objects.exists():
            return
        admin = get_user_model().objects.get(username="admin")
        kunde = p["Müller Maschinenbau GmbH"]

        def anlegen(art, partner, betreff, positionen, datum=None):
            b = Beleg.objects.create(belegart=art, partner=partner, betreff=betreff, erstellt_von=admin,
                                     zahlungsbedingung=partner.zahlungsbedingung,
                                     **({"belegdatum": datum} if datum else {}))
            for i, (nr, menge, preis) in enumerate(positionen, start=1):
                art_obj = a[nr]
                BelegPosition.objects.create(beleg=b, position=i * 10, artikel=art_obj, menge=Decimal(menge),
                                             einzelpreis=Decimal(preis or art_obj.verkaufspreis or art_obj.einkaufspreis))
            b.berechne_summen()
            b.save()
            return b

        def rechnung(partner, betreff, positionen, datum):
            """Ausgangsrechnung freigeben und festschreiben → Fibu-Automatik bucht Debitor an Erlöse/USt."""
            services.festschreiben(services.freigeben(anlegen("RECHNUNG", partner, betreff, positionen, datum),
                                                      admin), admin)

        weber = p["Autoteile Weber AG"]
        anlegen("ANGEBOT", weber, "Rahmenangebot Antriebseinheiten",
                [("F-5010", "250", None), ("F-5000", "500", "46.90")])
        # Ausgangsrechnungen 2026 (chronologisch, damit die Nummern zu den Demo-Kontoauszügen passen):
        rechnung(weber, "Antriebseinheiten Juni", [("F-5010", "30", None)], date(2026, 6, 15))  # RE-2026-00001 bezahlt
        rechnung(weber, "Antriebseinheiten August", [("F-5010", "40", None)], date(2026, 8, 14))  # 00002 überfällig
        rechnung(kunde, "Lagerböcke September", [("F-5000", "200", None)], date(2026, 9, 10))  # 00003 Skonto bezahlt
        rechnung(weber, "Lagerböcke Oktober", [("F-5000", "100", "46.90")], date(2026, 10, 2))  # 00004 Teilzahlung
        rechnung(kunde, "Lieferung KW 46", [("F-5000", "120", None), ("F-5010", "10", None)],
                 date(2026, 11, 16))  # RE-2026-00005 → Zahlung im CAMT-Demoauszug
        anlegen("BESTELLUNG", p["Stahlhandel Schmidt GmbH"], "Blechbestellung", [("R-1000", "2000", "1.15")])

    # ------------------------------------------------------------ Phase 4: Finanzbuchhaltung

    IBAN = {"Müller Maschinenbau GmbH": "DE89370400440532013000", "Autoteile Weber AG": "DE12500105170648489890",
            "Stahlhandel Schmidt GmbH": "DE75512108001245126199", "Normteile Becker KG": "DE02100100100006820101"}

    def _fibu(self, p):
        """Geschäftsjahr(e), Hausbank, Partner-IBANs und Eröffnungsbilanz 01.01.2026 (idempotent)."""
        from django.utils import timezone

        from apps.fibu import services as S
        from apps.fibu.models import Bankkonto

        for jahr in sorted({2026, timezone.localdate().year}):
            S.geschaeftsjahr_anlegen(jahr)
        Bankkonto.objects.get_or_create(iban="DE02120300000000202051", defaults={
            "bezeichnung": "Hausbank (Girokonto)", "bic": "BYLADEM1001", "konto": S.konto("1200")})
        for name, iban in self.IBAN.items():
            if name in p and not p[name].iban:
                p[name].iban = iban
                p[name].save(update_fields=["iban"])
        admin = get_user_model().objects.get(username="admin")
        # Eröffnungsbilanz (Werte passend zu den Lager-Anfangsbeständen); idempotent über quelle/quelle_id
        S.buchen(date(2026, 1, 1), "EB2026", "Eröffnungsbilanz 01.01.2026", [
            {"konto": "1200", "soll": "85000.00", "text": "Bank"},
            {"konto": "0210", "soll": "120000.00", "text": "Maschinen"},
            {"konto": "3970", "soll": "12933.00", "text": "Roh-, Hilfs- und Betriebsstoffe"},
            {"konto": "7110", "soll": "9612.00", "text": "Fertige Erzeugnisse"},
            {"konto": "0800", "haben": "50000.00", "text": "Gezeichnetes Kapital"},
            {"konto": "0630", "haben": "80000.00", "text": "Bankdarlehen"},
            {"konto": "0860", "haben": "97545.00", "text": "Gewinnvortrag"},
        ], quelle="demo_eb", quelle_id="2026", benutzer=admin)

    # Demo-Gläubiger-ID (Testkennung der Bundesbank) und SEPA-Mandate für zwei Kunden
    GLAEUBIGER_ID = "DE98ZZZ09999999999"
    BIC = {"Müller Maschinenbau GmbH": "COBADEFFXXX", "Autoteile Weber AG": "DEUTDEDBFRA",
           "Stahlhandel Schmidt GmbH": "SOLADES1PFO", "Normteile Becker KG": "MARKDEF1100"}
    MANDATE = (("Müller Maschinenbau GmbH", "CORE", date(2026, 1, 15)),
               ("Autoteile Weber AG", "B2B", date(2026, 2, 2)))

    def _sepa(self, p):
        """Gläubiger-ID, BICs und SEPA-Mandate (idempotent); nur wenn das Modul fibu_sepa installiert ist."""
        from django.apps import apps

        from apps.core.models import Mandant

        mandant = Mandant.aktuell()
        if mandant and not mandant.glaeubiger_id:
            Mandant.objects.filter(pk=mandant.pk).update(glaeubiger_id=self.GLAEUBIGER_ID)
        for name, bic in self.BIC.items():
            if name in p and not p[name].bic:
                p[name].bic = bic
                p[name].save(update_fields=["bic"])
        if not apps.is_installed("apps.fibu_sepa"):
            return
        from apps.fibu_sepa.models import SepaMandat

        for name, typ, datum in self.MANDATE:
            partner = p.get(name)
            if partner and partner.iban and not SepaMandat.objects.filter(partner=partner).exists():
                SepaMandat.objects.create(partner=partner, typ=typ, unterschrieben_am=datum, iban=partner.iban,
                                          bic=partner.bic)

    def _fibu_nach(self, p):
        """Eingangsrechnungen, Mahnhistorie und MT940-Kontoauszug Juli–November (nur einmalig).

        Der CAMT.053-Auszug docs/beispiele/camt053_demo.xml bleibt für den Demo-Ablauf in der Oberfläche übrig.
        """
        from pathlib import Path

        from django.conf import settings

        from apps.fibu import bank as B
        from apps.fibu import mahnwesen as MW
        from apps.fibu import services as S
        from apps.fibu.models import Bankimport, Bankumsatz, Eingangsrechnung, OffenerPosten, Periode
        from apps.wareneingang.models import Wareneingang

        if Eingangsrechnung.objects.exists() or Bankimport.objects.exists():
            return
        admin = get_user_model().objects.get(username="buchhaltung")
        schmidt, becker = p["Stahlhandel Schmidt GmbH"], p["Normteile Becker KG"]
        with transaction.atomic():
            # Wareneingangs-Events laufen per on_commit – hier sicherheitshalber idempotent nachbuchen
            for we in Wareneingang.objects.all():
                S.we_buchen(we, admin)

            def er_ohne_bestellung(lieferant, rnr, datum, positionen):
                er = Eingangsrechnung.objects.create(
                    nummer=S.naechste_nummer("FIBU_ER", S.timezone.localdate()), lieferant=lieferant,
                    rechnungsnummer=rnr, rechnungsdatum=datum, eingangsdatum=datum,
                    zahlungsbedingung=lieferant.zahlungsbedingung, erfasst_von=admin)
                for i, (bez, menge, preis) in enumerate(positionen, start=1):
                    er.positionen.create(position=i * 10, bezeichnung=bez, menge=Decimal(menge),
                                         einzelpreis=Decimal(preis), steuerschluessel=S.steuerschluessel("V19"))
                S.er_buchen(er, admin)
                return er

            er_ohne_bestellung(becker, "NB-26-0912", date(2026, 9, 15),
                               [("Normteile-Sortiment Instandhaltung", "1", "1250.00")])
            er_ohne_bestellung(schmidt, "SH-RE-2026-3980", date(2026, 10, 20),
                               [("Lohnzuschnitt Stahlbleche (Fremdbearbeitung)", "1", "6400.00")])
            # Rechnung zum Wareneingang: erfasst, Prüfung/Buchung erfolgt im Demo-Ablauf
            we = Wareneingang.objects.order_by("pk").first()
            if we:
                S.er_aus_wareneingang(we, "SH-RE-2026-4471", we.datum, admin)
            # Kontoauszug Juli–November importieren und abarbeiten
            datei = Path(settings.BASE_DIR) / "docs" / "beispiele" / "mt940_demo.sta"
            if datei.exists():
                imp = B.importieren(datei.read_bytes(), datei.name, admin)
                umsaetze = list(imp.umsaetze.order_by("buchungsdatum", "pk"))
                B.automatisch_zuordnen(umsaetze, admin)
                for u in Bankumsatz.objects.filter(bankimport=imp, status=Bankumsatz.Status.OFFEN):
                    zweck = u.verwendungszweck
                    if "Lohn/Gehalt" in zweck:
                        B.auf_konto_buchen(u, "4120", admin, text="Löhne und Gehälter Oktober 2026 (Sammelbuchung)")
                    elif "Miete" in zweck:
                        B.auf_konto_buchen(u, "4210", admin, steuerschluessel="V19", text="Miete Halle 3 11/2026")
                    elif "Teilzahlung" in zweck:
                        op = OffenerPosten.objects.filter(art="D", belegnr="RE-2026-00004", offen__gt=0).first()
                        if op:
                            B.zuordnen(u, [op], admin)
            # Mahnhistorie: Zahlungserinnerung Ende September (nach Bankabgleich) für RE-2026-00002
            try:
                MW.ausfuehren(MW.vorschlag(date(2026, 9, 25), admin), admin)
            except S.FibuFehler:
                pass
            # Perioden Januar–September abgeschlossen: Buchungen festgeschrieben (GoBD) und gesperrt
            for periode in Periode.objects.filter(geschaeftsjahr__jahr=2026, nummer__lte=9, gesperrt=False):
                S.periode_sperren(periode, admin)
    def _anlagen(self, p):
        """P3 Feature 2: Beispielanlagen (inkl. Altanlage mit übernommener AfA), AfA-Lauf 10/2026 und Investitionen.

        Der AfA-Lauf 11/2026 bleibt offen (Erinnerung im Dashboard, Demo-Ablauf in der Oberfläche)."""
        from apps.anlagen import services as A
        from apps.anlagen.models import Anlage, Anlagenklasse

        if Anlage.objects.exists():
            return
        U = get_user_model().objects
        buchhaltung, leitung = U.get(username="buchhaltung"), U.get(username="leitung")
        k = {kl.code: kl for kl in Anlagenklasse.objects.all()}
        if not {"MASCHINEN", "PKW", "EDV"} <= set(k):
            return
        schmidt = p["Stahlhandel Schmidt GmbH"]
        with transaction.atomic():
            A.anlage_anlegen(buchhaltung, klasse=k["MASCHINEN"], bezeichnung="Abkantpresse AP-160",
                             anschaffungsdatum=date(2026, 3, 12), anschaffungskosten=Decimal("84000.00"),
                             lieferant=schmidt, kostenstelle="1000", standort="Halle 3", seriennummer="AP160-2291")
            A.anlage_anlegen(buchhaltung, klasse=k["PKW"], bezeichnung="Transporter VW Crafter M-WK 2025",
                             anschaffungsdatum=date(2024, 5, 6), anschaffungskosten=Decimal("42000.00"),
                             kostenstelle="9000", uebernahme_bis=date(2025, 12, 31),
                             afa_uebernahme=Decimal("11666.67"), bemerkung="Übernahme aus dem Altsystem")
            A.anlage_anlegen(buchhaltung, klasse=k["EDV"], bezeichnung="Notebook Konstruktion",
                             anschaffungsdatum=date(2026, 10, 2), anschaffungskosten=Decimal("749.00"),
                             kostenstelle="2000")
            A.afa_buchen(2026, 10, buchhaltung)
            inv = A.investition_anlegen(buchhaltung, titel="CNC-Drehmaschine Ersatz DM-2", jahr=2027, monat=4,
                                        kostenstelle="1000", klasse=k["MASCHINEN"], planbetrag=Decimal("125000.00"),
                                        prioritaet="1", beschreibung="Ersatz der Drehmaschine Baujahr 2004")
            A.investition_status(inv, "genehmigen", leitung)
            A.investition_anlegen(buchhaltung, titel="Gabelstapler Elektro 2,5 t", jahr=2027, monat=7,
                                  kostenstelle="3000", klasse=k["MASCHINEN"], planbetrag=Decimal("38000.00"))

    def _projekte(self, p):
        """P3 Feature 3: Kundenprojekt (aktiv, mit Phasen, Meilensteinen, Belegzuordnung und Stundenbuchung) und ein
        internes Projekt in Planung – Termine relativ zu heute, damit Gantt und Ampeln sinnvoll aussehen."""
        from apps.einkauf.models import Bestellung
        from apps.projekte import services as P
        from apps.projekte.models import Projekt
        from apps.produktion.models import Fertigungsauftrag

        if Projekt.objects.exists():
            return
        U = get_user_model().objects
        leitung, vertrieb = U.get(username="leitung"), U.get(username="vertrieb")
        heute = timezone.localdate()
        with transaction.atomic():
            prj = P.projekt_anlegen(vertrieb, titel="Sondermaschine Biegezelle BZ-3",
                                    kunde=p["Müller Maschinenbau GmbH"], kostenstelle="1000", verantwortlich=leitung, start=heute - timedelta(40),
                                    ende=heute + timedelta(80), budget_material=Decimal("18000.00"),
                                    budget_fremdleistung=Decimal("6000.00"), budget_personal=Decimal("9000.00"),
                                    budget_sonstiges=Decimal("1500.00"),
                                    beschreibung="Konstruktion, Fertigung und Inbetriebnahme beim Kunden")
            konstr = P.phase_speichern(prj, {"name": "Konstruktion", "start": heute - timedelta(40),
                                             "ende": heute - timedelta(5), "fortschritt": 100, "reihenfolge": 10})
            fert = P.phase_speichern(prj, {"name": "Fertigung und Montage", "start": heute - timedelta(5),
                                           "ende": heute + timedelta(50), "fortschritt": 20, "vorgaenger": konstr,
                                           "reihenfolge": 20})
            ibn = P.phase_speichern(prj, {"name": "Inbetriebnahme beim Kunden", "start": heute + timedelta(51),
                                          "ende": heute + timedelta(80), "fortschritt": 0, "vorgaenger": fert,
                                          "reihenfolge": 30})
            ms = P.meilenstein_speichern(prj, {"name": "Design-Freeze", "termin": heute - timedelta(6),
                                               "phase": konstr})
            P.meilenstein_erreicht(ms, leitung, heute - timedelta(6))
            P.meilenstein_speichern(prj, {"name": "Vorabnahme im Werk", "termin": heute + timedelta(48), "phase": fert})
            P.meilenstein_speichern(prj, {"name": "Endabnahme", "termin": heute + timedelta(80), "phase": ibn})
            P.projekt_status(prj, "starten", leitung)
            best = Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG, projektzuordnung__isnull=True).exclude(
                status=Bestellung.Status.STORNIERT).order_by("pk").first()
            if best:
                P.zuordnen(prj, "BESTELLUNG", best, leitung, phase=fert)
            fa = Fertigungsauftrag.objects.filter(projektzuordnung__isnull=True).exclude(
                status=Fertigungsauftrag.Status.STORNIERT).order_by("pk").first()
            if fa:
                P.zuordnen(prj, "FERTIGUNGSAUFTRAG", fa, leitung, phase=fert)
            P.buchen(prj, leitung, datum=heute - timedelta(10), text="Konstruktionsstunden KW-Abschluss",
                     stunden=Decimal("24"), phase=konstr)
            P.buchen(prj, leitung, datum=heute - timedelta(3), kostenart="SONSTIGES", text="Reisekosten Kundentermin",
                     betrag=Decimal("312.40"))
            P.projekt_anlegen(leitung, titel="Einführung Schweißroboter (intern)", kostenstelle="1000",
                              start=heute + timedelta(30), ende=heute + timedelta(150),
                              budget_fremdleistung=Decimal("25000.00"), budget_personal=Decimal("4000.00"))

    def _workflows(self):
        """P3 Feature 10: Bestellfreigabe ab 5.000 € in zwei Stufen (Einkaufsleitung, ab 20.000 € zusätzlich die
        Geschäftsführung) – bewusst zuletzt, damit die übrigen Demodaten ohne Freigabekette entstehen. Ein Entwurf
        ab 5.000 € wird als Beispielvorgang eingereicht."""
        from apps.einkauf.models import Bestellung
        from apps.workflows import services as W
        from apps.workflows.models import Definitionsschritt, Genehmigerart, WorkflowFehler, Workflowdefinition

        if Workflowdefinition.objects.exists():
            return
        U = get_user_model().objects
        admin, einkauf = U.get(username="admin"), U.get(username="einkauf")
        with transaction.atomic():
            d = Workflowdefinition.objects.create(
                name="Bestellfreigabe ab 5.000 €", prozess="einkauf.bestellung", betrag_ab=Decimal("5000.00"),
                beschreibung="Bestellungen ab 5.000 € netto gibt die Einkaufsleitung frei, ab 20.000 € zusätzlich "
                             "die Geschäftsführung.", erstellt_von=admin)
            Definitionsschritt.objects.create(definition=d, reihenfolge=10, name="Einkaufsleitung",
                                              art=Genehmigerart.MODULRECHT, frist_stunden=24, eskalation_benutzer=admin)
            Definitionsschritt.objects.create(definition=d, reihenfolge=20, name="Geschäftsführung",
                                              art=Genehmigerart.BENUTZER, benutzer=admin,
                                              betrag_ab=Decimal("20000.00"), frist_stunden=48)
        for best in Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG, status=Bestellung.Status.ENTWURF
                                              ).order_by("pk"):
            if W.ist_pflichtig(best, "einkauf.bestellung"):
                try:
                    W.starten(best, "einkauf.bestellung", einkauf, "Bitte freigeben (Demodaten).")
                except WorkflowFehler:
                    pass
                break

    def _zeiterfassung(self):
        """P4 Feature 11: Betriebsvereinbarung in Kraft (Mindestgruppe 3, Leistungsprofile aus), Anwesenheiten der
        Wochen vor den Produktions-Demodaten mit typischen ArbZG-Befunden (10,5-h-Tag, kurze Ruhezeit, fehlende Pause,
        Sonntagsarbeit), eine protokollierte Korrektur und ein Prüflauf (nur einmalig)."""
        from datetime import datetime, time, timedelta

        from django.utils import timezone

        from apps.produktion.models import Anwesenheit
        from apps.stammdaten.models import Mitarbeiter
        from apps.zeiterfassung import services as Z
        from apps.zeiterfassung.models import Betriebsvereinbarung

        if Betriebsvereinbarung.objects.exists():
            return
        admin = get_user_model().objects.get(username="admin")
        heute = timezone.localdate()
        tz = timezone.get_current_timezone()
        ma = {m.personalnummer: m for m in Mitarbeiter.objects.filter(personalnummer__in=[
            "P1001", "P1002", "P1003", "P1004", "P1005"])}
        if len(ma) < 5:
            return

        def t(tag, hhmm):
            h, m = map(int, hhmm.split(":"))
            return timezone.make_aware(datetime.combine(tag, time(h, m)), tz)

        werktage = [heute - timedelta(days=d) for d in range(30, 8, -1) if (heute - timedelta(days=d)).weekday() < 5]
        sonntag = next(heute - timedelta(days=d) for d in range(9, 16) if (heute - timedelta(days=d)).weekday() == 6)
        spaet = next(i for i in range(5, len(werktage) - 1) if (werktage[i + 1] - werktage[i]).days == 1)
        sonder = {  # (Personalnummer, Index Werktag) → Blöcke
            ("P1002", 3): [("06:00", "11:00"), ("11:30", "17:00")],   # 10,5 h → über 10 Stunden
            ("P1004", spaet): [("12:00", "16:00"), ("16:30", "22:00")],  # Spätschicht, am Folgetag Frühschicht:
            #                                                             Ruhezeit nur 8 h
            ("P1005", 8): [("06:00", "13:00")],                        # 7 h ohne Pause
            ("P1001", 10): [("06:00", "10:00"), ("10:30", "15:15")],  # 8,75 h → Warnung über 8 Stunden
        }
        with transaction.atomic():
            bv = Betriebsvereinbarung.objects.create(
                bezeichnung="BV Arbeitszeit & BDE", aktenzeichen="2026/01", gueltig_ab=heute.replace(month=1, day=1),
                mindestgruppe=3, terminal_warnungen=True, leistungsprofile=False, erstellt_von=admin,
                bemerkung="Regelt Erfassung von Kommen/Gehen und Auftragszeiten am BDE-Terminal. Auswertungen je "
                          "Person nur zur Arbeitszeitkontrolle, Lohnabrechnung und Klärung; keine Leistungsprofile.")
            Z.bv_in_kraft_setzen(bv, admin)
            neu = []
            for i, tag in enumerate(werktage):
                for nr, m in ma.items():
                    for von, bis in sonder.get((nr, i), [("06:00", "10:00"), ("10:30", "14:30")]):
                        neu.append(Anwesenheit(mitarbeiter=m, kommen=t(tag, von), gehen=t(tag, bis)))
            neu.append(Anwesenheit(mitarbeiter=ma["P1003"], kommen=t(sonntag, "08:00"), gehen=t(sonntag, "12:00"),
                                   bemerkung="Inventurvorbereitung"))
            Anwesenheit.objects.bulk_create(neu)
            vergessen = Anwesenheit.objects.filter(mitarbeiter=ma["P1003"], kommen=t(werktage[1], "10:30")).first()
            if vergessen:
                Z.anwesenheit_korrigieren(vergessen, kommen=vergessen.kommen, gehen=t(werktage[1], "14:45"),
                                          grund="Gehen-Buchung vergessen, laut Schichtbuch 14:45", benutzer=admin)
        Z.pruefung_ausfuehren(werktage[0] - timedelta(days=1), heute - timedelta(days=1), admin)

    def _intercompany(self):
        """P4 Feature 13: Konzernkreis mit Tochter (Organschaft, Vollkonsolidierung) und EU-Gemeinschaftsunternehmen
        (Quote 50 %), gebuchte Verrechnungen (Umlage, Lizenz, Warenlieferung, Leistung des Partners), ein Entwurf,
        eine abgestimmte und eine offene Saldenabstimmung mit Differenz (nur einmalig)."""
        from datetime import timedelta
        from decimal import Decimal

        from django.utils import timezone

        from apps.intercompany import services as IC
        from apps.intercompany.models import Gesellschaft, ICVerrechnung
        from apps.stammdaten.models import Geschaeftspartner, Zahlungsbedingung

        if Gesellschaft.objects.filter(ist_eigene=False).exists():
            return
        admin = get_user_model().objects.get(username="admin")
        heute = timezone.localdate()
        zb = Zahlungsbedingung.objects.order_by("pk").first()
        IC.eigene_gesellschaft()
        ges = {}
        for kuerzel, name, land, ustid, quote, kons, organ in [
            ("MW-SVC", "Musterwerk Service GmbH", "DE", "DE287654321", "100", Gesellschaft.Konsolidierung.VOLL, True),
            ("MW-PL", "Musterwerk Polska Sp. z o.o.", "PL", "PL5260001246", "50", Gesellschaft.Konsolidierung.QUOTE,
             False),
        ]:
            p, _ = Geschaeftspartner.objects.get_or_create(name=name, defaults={
                "ist_kunde": True, "ist_lieferant": True, "ust_id": ustid, "zahlungsbedingung": zb,
                "email": f"buchhaltung@{kuerzel.lower()}.example"})
            ges[kuerzel] = IC.gesellschaft_speichern(Gesellschaft(
                kuerzel=kuerzel, name=name, land=land, ust_id=ustid, partner=p, beteiligung_prozent=Decimal(quote),
                konsolidierung=kons, organschaft=organ), admin)
        F, V, A = ICVerrechnung.Richtung.FORDERUNG, ICVerrechnung.Richtung.VERBINDLICHKEIT, ICVerrechnung.Art
        stichtag = heute - timedelta(days=heute.day)  # Ende Vormonat
        vorgaenge = [  # (Gesellschaft, Richtung, Art, Tage vor Stichtag, Text, Netto, buchen)
            ("MW-SVC", F, A.UMLAGE, 20, "Konzernumlage Verwaltung", "12500.00", True),
            ("MW-SVC", V, A.LEISTUNG, 12, "Wartung Maschinenpark", "3800.00", True),
            ("MW-PL", F, A.WARE, 15, "Lieferung Lagerböcke F-5000", "18400.00", True),
            ("MW-PL", F, A.LIZENZ, 5, "Lizenzgebühr Konstruktionsdaten", "2500.00", True),
            ("MW-PL", V, A.LEISTUNG, -3, "Montageunterstützung (Entwurf)", "1750.00", False),
        ]
        with transaction.atomic():
            for kuerzel, richtung, art, tage, text, netto, gebucht in vorgaenge:
                g = ges[kuerzel]
                v = IC.verrechnung_speichern(ICVerrechnung(
                    gesellschaft=g, richtung=richtung, art=art, datum=stichtag - timedelta(days=tage), text=text,
                    gegenkonto=IC.vorschlag_konto(g, richtung, art),
                    steuerschluessel=IC.vorschlag_steuer(g, richtung, art), betrag_netto=Decimal(netto)), admin)
                if gebucht:
                    IC.buchen(v, admin)
            a = IC.abstimmung_anlegen(ges["MW-SVC"], stichtag, admin)
            IC.partnersaldo_erfassen(a, -a.saldo_eigen, admin)
            IC.abschliessen(a, admin)
            b = IC.abstimmung_anlegen(ges["MW-PL"], stichtag, admin)
            IC.partnersaldo_erfassen(b, -(b.saldo_eigen - Decimal("2500.00")), admin)  # Lizenz beim Partner fehlt

    # ------------------------------------------------------------ Phase 2: Warenfluss

    def _lager(self, a, p):
        """Lagerorte, Dispositionsdaten und Anfangsbestände (nur wenn noch kein Lagerort existiert)."""
        from apps.lager import services as lager
        from apps.lager.models import ArtikelLager, Bestandsart, Lagerbewegung, Lagerort, Lagerplatz

        if Lagerort.objects.exists():
            return
        admin = get_user_model().objects.get(username="admin")
        with transaction.atomic():
            rl = Lagerort.objects.create(code="RL", bezeichnung="Rohstofflager", beschreibung="Halle 1, Regalanlage")
            fl = Lagerort.objects.create(code="FL", bezeichnung="Fertigwarenlager", beschreibung="Halle 3, Versand")
            Lagerort.objects.create(code="WE", bezeichnung="Wareneingang / QS-Zone", ist_wareneingang=True)
            plaetze = {c: Lagerplatz.objects.create(lagerort=rl, code=c, bezeichnung=b) for c, b in [
                ("RL-01", "Blechregal"), ("RL-02", "Langgutregal"), ("RL-03", "Kleinteile / Betriebsmittel")]}
            Lagerplatz.objects.create(lagerort=fl, code="FL-01", bezeichnung="Palettenplatz 1")
            schmidt, becker = p["Stahlhandel Schmidt GmbH"], p["Normteile Becker KG"]
            dispo = {
                # Nr: (Mindest, Melde, Bestellmenge, WBZ, Lieferant, Lagerort, QS)
                "R-1000": ("500", "2000", "3000", 10, schmidt, rl, True),
                "R-1010": ("200", "1000", "500", 10, schmidt, rl, False),
                "R-1020": ("2000", "5000", "10000", 5, becker, rl, False),
                "B-3100": ("20", "50", "100", 7, schmidt, rl, True),
                "W-3000": ("0", "0", "0", 60, None, rl, False),
                "F-5000": ("50", "100", "0", 0, None, fl, False),
                "F-5010": ("5", "10", "0", 0, None, fl, False),
            }
            for nr, (mindest, melde, menge, wbz, lief, ort, qs) in dispo.items():
                ArtikelLager.objects.update_or_create(artikel=a[nr], defaults={
                    "mindestbestand": Decimal(mindest), "meldebestand": Decimal(melde),
                    "bestellmenge": Decimal(menge), "wiederbeschaffungszeit_tage": wbz,
                    "bevorzugter_lieferant": lief, "standard_lagerort": ort, "qs_pflicht": qs})
            frei = Bestandsart.FREI
            anfang = [
                # Nr, Menge, Preis, Ort, Platz, Charge
                ("R-1000", "1800", "1.10", rl, plaetze["RL-01"], "CH-2026-0001"),
                ("R-1010", "420", "4.75", rl, plaetze["RL-02"], "CH-2026-0002"),
                ("R-1020", "3500", "0.06", rl, plaetze["RL-03"], None),
                ("B-3100", "80", "3.10", rl, plaetze["RL-03"], "CH-2026-0003"),
                ("W-3000", "1", "8500", rl, None, None),
                ("F-5000", "240", "31.20", fl, None, None),
                ("F-5010", "18", "118.00", fl, None, None),
            ]
            for nr, menge, preis, ort, platz, charge_nr in anfang:
                # Schweißdraht mit Mindesthaltbarkeit (Beispiel für den Bericht „Chargen mit MHD-Ablauf“)
                mhd = timezone.localdate() + timedelta(days=60) if nr == "B-3100" else None
                charge = lager.charge_holen(a[nr], charge_nr, anlegen=True, lieferant=schmidt,
                                            mhd=mhd) if charge_nr else None
                lager.buchen(Lagerbewegung.Art.ZUGANG, a[nr], Decimal(menge), nach=(ort, platz, frei), charge=charge,
                             preis=Decimal(preis), benutzer=admin, quelle="anfangsbestand",
                             grund="Anfangsbestand Datenübernahme")
            # Ein Entnahme-Beispiel für das Journal
            lager.buchen(Lagerbewegung.Art.ABGANG, a["R-1020"], Decimal("400"),
                         von=(rl, plaetze["RL-03"], frei), benutzer=admin, grund="Entnahme Montage (Demo)")

    def _einkauf(self, a, p):
        """Beispielbestellungen inkl. Teil-Wareneingang mit Charge in QS-Sperre (nur wenn noch keine existieren)."""
        from datetime import timedelta

        from django.utils import timezone

        from apps.einkauf import services as ek
        from apps.einkauf.models import Bestellung, BestellPosition
        from apps.lager.models import Lagerort
        from apps.wareneingang import services as we_services

        if Bestellung.objects.exists():
            return
        User = get_user_model()
        einkauf, lager_user = User.objects.get(username="einkauf"), User.objects.get(username="lager")
        heute = timezone.localdate()
        rl, we_ort = Lagerort.objects.get(code="RL"), Lagerort.objects.get(code="WE")
        schmidt, becker = p["Stahlhandel Schmidt GmbH"], p["Normteile Becker KG"]

        def anlegen(lieferant, positionen, typ=Bestellung.Typ.BESTELLUNG, termin=14, **kopf):
            b = Bestellung.objects.create(typ=typ, lieferant=lieferant, zahlungsbedingung=lieferant.zahlungsbedingung,
                                          lieferort=rl, liefertermin=heute + timedelta(days=termin),
                                          erstellt_von=einkauf, **kopf)
            for i, (nr, menge, preis) in enumerate(positionen, start=1):
                ek.position_vorbelegen(BestellPosition(
                    bestellung=b, position=i * 10, artikel=a[nr], menge=Decimal(menge),
                    einzelpreis=Decimal(preis) if preis else None, steuersatz=None,
                    liefertermin=heute + timedelta(days=termin))).save()
            b.berechne_summen()
            b.save()
            return b

        with transaction.atomic():
            # 1) Bestellung an Schmidt, freigegeben, teilgeliefert (R-1000 mit Charge in QS-Sperre)
            b1 = anlegen(schmidt, [("R-1000", "3000", "1.15"), ("R-1010", "500", "4.80")], termin=-2,
                         ihre_referenz="Angebot 2026-417", kopftext="Wir bestellen zu den vereinbarten Konditionen:")
            b1 = ek.freigeben(b1, einkauf)
            p1, p2 = b1.positionen.order_by("position")
            we_services.buchen(b1, [
                {"bestellposition": p1, "menge": Decimal("1200"), "chargennummer": "CH-2026-0101",
                 "lieferantencharge": "SH-88231", "herstelldatum": heute - timedelta(days=12),
                 "lieferpreis": Decimal("1.18")},
                {"bestellposition": p2, "menge": Decimal("500"), "chargennummer": "CH-2026-0102",
                 "lieferantencharge": "SH-88240"},
            ], lieferschein_nr="LS-448812", lagerort=we_ort, benutzer=lager_user,
                bemerkung="Teillieferung, Rest laut Lieferant in KW 49")
            # 2) Freigegebene Bestellung an Becker (offen, Termin in einer Woche)
            ek.freigeben(anlegen(becker, [("R-1020", "10000", "0.055")], termin=7), einkauf)
            # 3) Bestellentwurf Schweißdraht
            anlegen(schmidt, [("B-3100", "100", None)], termin=21)
            # 4) Anfrage Werkzeug
            ek.freigeben(anlegen(becker, [("W-3000", "1", "0")], typ=Bestellung.Typ.ANFRAGE, termin=60,
                                 kopftext="Bitte unterbreiten Sie uns ein Angebot für folgendes Werkzeug:"),
                         einkauf)
            ek.banf_anlegen(a["B-3100"], Decimal("50"), heute + timedelta(days=10),
                            "Mehrbedarf Schweißerei Auftrag Weber", User.objects.get(username="produktion"))

    def _lieferantenkatalog(self, a):
        """Lieferantenkatalog aus Lagerdaten/Bestellungen plus Beispielkonditionen (nur wenn noch leer)."""
        from apps.einkauf.katalog import aus_bestand_uebernehmen, staffeln_setzen
        from apps.einkauf.models import BestellPosition, Lieferantenartikel
        from apps.lager.models import ArtikelLager

        if Lieferantenartikel.objects.exists():
            return
        with transaction.atomic():
            aus_bestand_uebernehmen(Lieferantenartikel, ArtikelLager, BestellPosition)
            beispiele = {
                # Nr: (Lief.-Art.-Nr., Mindestmenge, VE, Staffeln [(ab, Preis)])
                "R-1000": ("SH-DC01-15", "500", "0", [("5000", "1.05")]),
                "R-1010": ("SH-C45-20", "50", "0", [("1000", "4.50"), ("2000", "4.35")]),
                "R-1020": ("NB-933-M8X20", "1000", "500", [("20000", "0.05")]),
            }
            for nr, (lief_nr, mindest, ve, staffeln) in beispiele.items():
                for e in Lieferantenartikel.objects.filter(artikel=a[nr], hauptlieferant=True):
                    e.lieferanten_artikelnummer = e.lieferanten_artikelnummer or lief_nr
                    e.mindestmenge, e.verpackungseinheit = Decimal(mindest), Decimal(ve)
                    e.save()
                    staffeln_setzen(e, [(Decimal(ab), Decimal(p)) for ab, p in staffeln])

    def _produktion(self, a):
        """Mitarbeiter, Fertigungsaufträge mit Stempelungen/Rückmeldungen der letzten Werktage (nur einmalig)."""
        from datetime import datetime, time, timedelta

        from django.utils import timezone

        from apps.lager.models import Bestand, Lagerort
        from apps.produktion import services as fs
        from apps.produktion.models import Fertigungsauftrag, Stempelung
        from apps.stammdaten.models import Mitarbeiter

        User = get_user_model()
        prod = User.objects.get(username="produktion")
        mitarbeiter = {}
        for nr, ausweis, vor, nach, lg, lohn, richt, user in [
            ("P1001", "0001001", "Klaus", "Becker", "LG5", "17.50", "19.25", prod),
            ("P1002", "0001002", "Ayşe", "Yılmaz", "LG5", "17.50", "19.25", None),
            ("P1003", "0001003", "Jan", "Nowak", "LG4", "13.50", "16.00", None),
            ("P1004", "0001004", "Sabine", "Krüger", "LG6", "19.00", "21.00", None),
            ("P1005", "0001005", "Tobias", "Wagner", "LG4", "15.50", "17.00", None),
        ]:
            ma, _ = Mitarbeiter.objects.get_or_create(personalnummer=nr, defaults={
                "ausweisnummer": ausweis, "vorname": vor, "nachname": nach, "lohngruppe": lg,
                "stundenlohn": Decimal(lohn), "akkordrichtsatz": Decimal(richt), "benutzer": user})
            mitarbeiter[nr] = ma
        if Fertigungsauftrag.objects.exists():
            return
        jetzt = timezone.localtime()
        heute = jetzt.date()
        tage = []  # die letzten vier Werktage vor heute
        tag = heute
        while len(tage) < 4:
            tag -= timedelta(days=1)
            if tag.weekday() < 5:
                tage.insert(0, tag)
        tz = timezone.get_current_timezone()

        def t(tag_idx, hhmm):
            h, m = map(int, hhmm.split(":"))
            return timezone.make_aware(datetime.combine(tage[tag_idx], time(h, m)), tz)

        def schicht(nr, tag_idx, von="06:00", bis="14:30"):
            fs.kommen(mitarbeiter[nr], t(tag_idx, von))
            return lambda: fs.gehen(mitarbeiter[nr], t(tag_idx, bis))

        def arbeit(nr, ag, tag_idx, von, bis, gut=0, ausschuss=0, grund="", ruesten=False, ende=False):
            ma = mitarbeiter[nr]
            fs.stempel_start(ma, ag, Stempelung.Taetigkeit.RUESTEN if ruesten else Stempelung.Taetigkeit.FERTIGEN,
                             zeit=t(tag_idx, von))
            fs.stempel_beenden(ma, Stempelung.EndeArt.ENDE if ende else Stempelung.EndeArt.UNTERBRECHUNG,
                               zeit=t(tag_idx, bis), gut=gut, ausschuss=ausschuss, grund=grund, benutzer=prod)

        def ag(fa, pos):
            return fa.arbeitsgaenge.get(position=pos)

        fl = Lagerort.objects.get(code="FL")
        with transaction.atomic():
            # FA 1: Halbzeug H-2000 (200 Stk) – komplett gefertigt und eingelagert
            fa1 = fs.fa_anlegen(a["H-2000"], 200, starttermin=tage[0], termin=tage[0], ziel_lagerort=fl,
                                bemerkung="Zuschnitte für Lagerbock-Serie", benutzer=prod)
            fa1, _ = fs.freigeben(fa1, prod)
            blech = Bestand.objects.filter(artikel=a["R-1000"], charge__chargennummer="CH-2026-0001",
                                           bestandsart="FREI").first()
            fs.material_entnehmen(fa1, fa1.materialien.get(), fa1.materialien.get().soll_menge, bestand=blech,
                                  benutzer=prod)
            g3, g5 = schicht("P1003", 0), schicht("P1005", 0)
            arbeit("P1003", ag(fa1, 10), 0, "06:10", "06:22", ruesten=True)
            arbeit("P1003", ag(fa1, 10), 0, "06:22", "07:20", gut=96, ausschuss=2, grund="MASS")
            arbeit("P1003", ag(fa1, 10), 0, "07:35", "08:15", gut=104, ende=True)
            arbeit("P1005", ag(fa1, 20), 0, "09:10", "09:52", gut=200, ende=True)
            g3()
            g5()
            fs.fertigmelden(fa1, 200, lagerort=fl, abschliessen=True, benutzer=prod)

            # FA 2: Lagerbock F-5000 (100 Stk) – in Arbeit, teilweise fertig gemeldet
            fa2 = fs.fa_anlegen(a["F-5000"], 100, starttermin=tage[1], termin=heute + timedelta(days=3),
                                bemerkung="Kundenauftrag Müller Maschinenbau", benutzer=prod)
            fa2, _ = fs.freigeben(fa2, prod)
            fs.restmaterial_entnehmen(fa2, prod)
            g5, g1 = schicht("P1005", 1), schicht("P1001", 1)
            arbeit("P1005", ag(fa2, 10), 1, "06:05", "06:35", gut=100, ende=True)
            arbeit("P1001", ag(fa2, 20), 1, "06:45", "07:13", ruesten=True)
            arbeit("P1001", ag(fa2, 20), 1, "07:13", "07:45", gut=99, ausschuss=1, grund="EINRICHTEN", ende=True)
            g5()
            g1()
            g2 = schicht("P1002", 2)
            arbeit("P1002", ag(fa2, 30), 2, "06:00", "06:09", ruesten=True)
            arbeit("P1002", ag(fa2, 30), 2, "06:09", "07:15", gut=30)
            arbeit("P1002", ag(fa2, 30), 2, "07:30", "08:40", gut=28, ausschuss=0)
            g2()
            g2, g4 = schicht("P1002", 3), schicht("P1004", 3)
            arbeit("P1002", ag(fa2, 30), 3, "06:00", "07:05", gut=26, ausschuss=1, grund="BEARBEITUNG")
            arbeit("P1004", ag(fa2, 40), 3, "08:00", "09:05", gut=40)
            g2()
            fs.fertigmelden(fa2, 40, lagerort=fl, benutzer=prod)

            # FA 3: Welle H-2010 (20 Stk) – Drehen läuft, Nacharbeit gemeldet
            fa3 = fs.fa_anlegen(a["H-2010"], 20, starttermin=tage[3], termin=heute + timedelta(days=5),
                                benutzer=prod)
            fa3, _ = fs.freigeben(fa3, prod)
            rund = Bestand.objects.filter(artikel=a["R-1010"], bestandsart="FREI", menge__gt=0).order_by("pk").first()
            if rund:
                m = fa3.materialien.get()
                fs.material_entnehmen(fa3, m, m.soll_menge, bestand=rund, benutzer=prod)
            arbeit("P1004", ag(fa3, 10), 3, "09:20", "09:45", ruesten=True)
            arbeit("P1004", ag(fa3, 10), 3, "09:45", "10:20", gut=12)
            g4()
            fs.rueckmelden(ag(fa3, 10), 0, 0, "", 1, mitarbeiter=mitarbeiter["P1004"], benutzer=prod,
                           bemerkung="Durchmesser an Oberkante – nacharbeiten", zeitpunkt=t(3, "10:21"))

            # FA 4: Antriebseinheit F-5010 – Entwurf (zeigt Fehlteile/Unteraufträge)
            fs.fa_anlegen(a["F-5010"], 20, termin=heute + timedelta(days=14), benutzer=prod,
                          bemerkung="Rahmenauftrag Autoteile Weber")

            # heute: zwei Mitarbeiter angemeldet, einer am Arbeitsgang angestempelt
            beginn = jetzt - timedelta(minutes=40)
            fs.kommen(mitarbeiter["P1002"], beginn - timedelta(minutes=20))
            fs.stempel_start(mitarbeiter["P1002"], ag(fa2, 30), zeit=beginn)
            fs.kommen(mitarbeiter["P1004"], beginn - timedelta(minutes=10))

    # ------------------------------------------------------------------ Phase 5: Vertrieb und Versand
    def _vertrieb(self, a, p):
        """CRM, Angebote, Aufträge (manuell, Shop-API, EDIFACT), Lieferscheine, Touren, ZUGFeRD-Rechnungen."""
        from datetime import timedelta
        from pathlib import Path

        from django.conf import settings
        from django.utils import timezone

        from apps.stammdaten.models import Zahlungsbedingung
        from apps.lager.models import Lagerort
        from apps.versand import services as VS
        from apps.versand.models import Fahrzeug, PlzKoordinate, Region, Tour
        from apps.vertrieb import api as shop_api, edifact as ED, services as S
        from apps.vertrieb.models import (Aktivitaet, EdiArtikelZuordnung, EdiPartner, Kundenpreis, Lead, Shop,
                                          Verkaufschance)

        if Lead.objects.exists():
            return
        User = get_user_model()
        vt, lg = User.objects.get(username="vertrieb"), User.objects.get(username="lager")
        heute = timezone.localdate()
        jetzt = timezone.now()

        with transaction.atomic():
            # Versandgewichte (für Tourenplanung/Auslastung)
            a["F-5000"].gewicht_kg, a["F-5010"].gewicht_kg = Decimal("2.4"), Decimal("11.5")
            for nr in ("F-5000", "F-5010"):
                a[nr].save(update_fields=["gewicht_kg"])
            # Fahrzeuge, Regionen, lokale PLZ-Koordinaten (Ortsmittelpunkte, ohne Online-Dienst)
            sprinter = Fahrzeug.objects.create(kennzeichen="S-MW 102", bezeichnung="Sprinter (3,5 t)", max_kg=1100,
                                               max_paletten=4, fahrer="Tim Kurier")
            lkw75 = Fahrzeug.objects.create(kennzeichen="S-MW 101", bezeichnung="LKW 7,5 t mit Ladebordwand",
                                            max_kg=2800, max_paletten=15, fahrer="Jürgen Fahrer")
            lkw12 = Fahrzeug.objects.create(kennzeichen="S-MW 103", bezeichnung="LKW 12 t", max_kg=5000,
                                            max_paletten=18, fahrer="Olga Fernverkehr")
            Region.objects.create(code="STGT", name="Großraum Stuttgart", plz_bereiche="70-71",
                                  liefertage="1,2,3,4,5", sortierung="ENTFERNUNG", standard_fahrzeug=sprinter)
            Region.objects.create(code="NECKAR", name="Neckar / Alb / Rems", plz_bereiche="72-74",
                                  liefertage="2,4", sortierung="PLZ", standard_fahrzeug=lkw75)
            Region.objects.create(code="BAYERN", name="Bayern Süd", plz_bereiche="80-87",
                                  liefertage="1,3,5", sortierung="ENTFERNUNG", standard_fahrzeug=lkw12)
            for plz, ort, br, la in [
                    ("70565", "Stuttgart-Vaihingen", "48.7270", "9.1060"), ("70469", "Stuttgart-Feuerbach", "48.8150", "9.1600"),
                    ("70499", "Stuttgart-Weilimdorf", "48.8130", "9.1080"), ("71634", "Ludwigsburg", "48.8950", "9.1920"),
                    ("73728", "Esslingen am Neckar", "48.7406", "9.3108"), ("73614", "Schorndorf", "48.8050", "9.5270"),
                    ("72764", "Reutlingen", "48.4914", "9.2043"), ("80804", "München", "48.1700", "11.5770"),
                    ("85049", "Ingolstadt", "48.7650", "11.4250"), ("86150", "Augsburg", "48.3668", "10.8986")]:
                PlzKoordinate.objects.create(plz=plz, ort=ort, breite=Decimal(br), laenge=Decimal(la))
            # Kundenpreise / Staffeln
            mueller, weber = p["Müller Maschinenbau GmbH"], p["Autoteile Weber AG"]
            Kundenpreis.objects.create(partner=mueller, artikel=a["F-5000"], ab_menge=1, preis=Decimal("46.00"))
            Kundenpreis.objects.create(partner=mueller, artikel=a["F-5000"], ab_menge=100, preis=Decimal("44.50"))
            Kundenpreis.objects.create(artikel=a["F-5010"], ab_menge=10, rabatt_prozent=Decimal("5"))
            Kundenpreis.objects.create(partner=weber, artikel=a["F-5000"], ab_menge=1, preis=Decimal("46.90"))

            # CRM: Leads in allen Status, Aktivitäten mit Wiedervorlage, Chancen
            def lead(firma, person, plz, ort, strasse, quelle, status=Lead.Status.NEU):
                return Lead.objects.create(firma=firma, ansprechpartner=person, plz=plz, ort=ort, strasse=strasse,
                                           quelle=quelle, status=status, zustaendig=vt,
                                           email=f"einkauf@{firma.split()[0].lower()}.example", telefon="+49 711 000000")

            def akt(art, betreff, l=None, partner=None, tage=0, wv=None, notiz=""):
                return Aktivitaet.objects.create(art=art, betreff=betreff, lead=l, partner=partner, notiz=notiz,
                                                 zeitpunkt=jetzt - timedelta(days=tage), zustaendig=vt,
                                                 wiedervorlage=(heute + timedelta(days=wv)) if wv is not None else None)

            l_rems = lead("Kunststofftechnik Rems GmbH", "Jonas Rems", "73614", "Schorndorf", "Gmünder Str. 8", "Messe AMB")
            akt("NOTIZ", "Messekontakt AMB – Interesse an Lagerböcken", l_rems, tage=6)
            akt("ANRUF", "Erstgespräch vereinbaren", l_rems, tage=1, wv=0, notiz="Rückruf zugesagt")
            l_alb = lead("Feinmechanik Albrecht KG", "Petra Albrecht", "72764", "Reutlingen", "Lederstraße 31",
                         "Website", Lead.Status.QUALIFIZIERT)
            akt("BESUCH", "Werksbesichtigung und Bedarfsanalyse", l_alb, tage=4, wv=5,
                notiz="Jahresbedarf ca. 250 Antriebseinheiten, Muster gewünscht")
            Verkaufschance.objects.create(titel="Rahmenvertrag Antriebseinheiten 2027", lead=l_alb,
                                          phase="VERHANDLUNG", wert=Decimal("42000"), wahrscheinlichkeit=50,
                                          abschluss_erwartet=heute + timedelta(days=40), zustaendig=vt)
            l_huber = lead("Metallbau Huber", "Franz Huber", "86150", "Augsburg", "Haunstetter Str. 2", "Kaltakquise",
                           Lead.Status.VERLOREN)
            akt("EMAIL", "Absage: Preis zu hoch, bleibt beim Bestandslieferanten", l_huber, tage=12)
            Verkaufschance.objects.create(titel="Lagerböcke Hallenausbau", lead=l_huber, phase="VERLOREN",
                                          wert=Decimal("6500"), wahrscheinlichkeit=0, zustaendig=vt)
            # Lead mit offenem Angebot
            l_sommer = lead("Präzisionsteile Sommer GmbH", "Lisa Sommer", "71634", "Ludwigsburg", "Solitudeallee 50",
                            "Empfehlung", Lead.Status.QUALIFIZIERT)
            sommer = S.lead_umwandeln(l_sommer, vt)
            sommer.zahlungsbedingung = Zahlungsbedingung.objects.get(code="30N")
            sommer.save()
            an_sommer = S.angebot_anlegen(sommer, [(a["F-5010"], 12)], vt, "Angebot Antriebseinheiten AE-1",
                                          freigeben=True)
            Verkaufschance.objects.create(titel="Erstauftrag AE-1", lead=l_sommer, partner=sommer, phase="ANGEBOT",
                                          wert=an_sommer.summe_netto, wahrscheinlichkeit=60, angebot=an_sommer,
                                          abschluss_erwartet=heute + timedelta(days=14), zustaendig=vt)
            akt("ANRUF", "Nachfassen zum Angebot " + an_sommer.nummer, partner=sommer, wv=3)
            # Lead → Kunde → Angebot → Auftrag (wird unten geliefert, auf Tour gesetzt und berechnet)
            l_hyd = lead("Hydraulik Neckar GmbH", "Stefan Brandt", "70469", "Stuttgart", "Borsigstraße 14",
                         "Website", Lead.Status.QUALIFIZIERT)
            akt("BESUCH", "Vorstellung Produktprogramm", l_hyd, tage=20)
            hyd = S.lead_umwandeln(l_hyd, vt)
            hyd.zahlungsbedingung, hyd.ust_id = Zahlungsbedingung.objects.get(code="30N"), "DE287654321"
            hyd.save()
            an_hyd = S.angebot_anlegen(hyd, [(a["F-5000"], 20), (a["F-5010"], 2)], vt, "Angebot Erstbestellung",
                                       freigeben=True)
            Verkaufschance.objects.create(titel="Erstbestellung Hydraulik Neckar", lead=l_hyd, partner=hyd,
                                          phase="ANGEBOT", wert=an_hyd.summe_netto, wahrscheinlichkeit=80,
                                          angebot=an_hyd, zustaendig=vt)
            akt("ANRUF", "Bestandskunde: Jahresgespräch planen", partner=mueller, tage=2, wv=-1)

        fl = Lagerort.objects.get(code="FL")
        lieferungen = []

        def liefern(auftrag, mengen=None, paletten="1", packstuecke=2, buchen=True):
            lf = S.lieferung_anlegen(auftrag, mengen, lg, lieferdatum=heute)
            lf.paletten, lf.packstuecke = Decimal(paletten), packstuecke
            lf.save(update_fields=["paletten", "packstuecke"])
            if buchen:
                lf = S.warenausgang_buchen(lf, lg)
            lieferungen.append(lf)
            return lf

        # 1) Hydraulik: aus Angebot übernommen, komplett geliefert, berechnet
        a_hyd = S.auftrag_bestaetigen(S.auftrag_aus_angebot(an_hyd, vt, "HN-4711"), vt)
        lf_hyd = liefern(a_hyd, paletten="1", packstuecke=3)
        # 2) Müller: manueller Auftrag mit Teillieferung, Rest über LVS in Kommissionierung (Rückstand)
        a_mue = S.auftrag_anlegen(mueller, [
            {"artikel": a["F-5000"], "menge": 120, "liefertermin": heute - timedelta(days=3)},
            {"artikel": a["F-5010"], "menge": 4, "liefertermin": heute - timedelta(days=3)}],
            vt, ihre_referenz="MM-2026-0815", liefertermin=heute - timedelta(days=3))
        a_mue = S.auftrag_bestaetigen(a_mue, vt)
        pos = {x.artikel.artikelnummer: x for x in a_mue.positionen.all()}
        lf_mue = liefern(a_mue, {pos["F-5000"].pk: 80, pos["F-5010"].pk: 4}, paletten="2", packstuecke=5)
        lf_mue_rest = liefern(a_mue, paletten="1", packstuecke=2, buchen=False)
        VS.lvs_export([lf_mue_rest], "JSON", lg)
        # 3) Müller: neuer Auftrag mit Fertigungsbedarf (nur erfasst)
        S.auftrag_anlegen(mueller, [{"artikel": a["F-5010"], "menge": 30}], vt, ihre_referenz="MM-2026-0902",
                          liefertermin=heute + timedelta(days=21), bemerkung="Verfügbarkeit prüfen – Fertigungsbedarf")
        # 4) Shop-Bestellung über die REST-API-Logik (Neukunde wird angelegt, Auftrag automatisch bestätigt)
        shop = Shop.objects.create(name="Musterwerk B2B-Shop", lagerort=fl, auto_bestaetigen=True,
                                   zahlungsbedingung=Zahlungsbedingung.objects.get(code="14N"))
        shop.token_hash, shop.token_anfang = shop_api.token_hash(DEMO_SHOP_TOKEN), DEMO_SHOP_TOKEN[:8]
        shop.save(update_fields=["token_hash", "token_anfang"])
        daten = {"externe_nummer": "B2B-100045", "liefertermin": heute,
                 "kunde": {"name": "Werkstatt Keller e.K.", "strasse": "Solitudestraße 220", "plz": "70499",
                           "ort": "Stuttgart", "land": "DE", "email": "bestellung@keller-werkstatt.example"},
                 "positionen": [{"artikelnummer": "F-5000", "menge": Decimal("10")},
                                {"artikelnummer": "F-5010", "menge": Decimal("1")}]}
        sb, _ = shop_api.bestellung_anlegen(shop, daten, {"quelle": "Demodaten", "externe_nummer": "B2B-100045"})
        liefern(sb.auftrag, paletten="0.5", packstuecke=1)
        # 5) EDIFACT ORDERS von Autoteile Weber (docs/beispiele/orders_demo.edi)
        ep = EdiPartner.objects.create(partner=weber, gln="4298765000007")
        EdiArtikelZuordnung.objects.create(edi_partner=ep, kundenartikelnummer="WEB-LB200", artikel=a["F-5000"])
        EdiArtikelZuordnung.objects.create(edi_partner=ep, kundenartikelnummer="WEB-AE1", artikel=a["F-5010"])
        datei = Path(settings.BASE_DIR) / "docs" / "beispiele" / "orders_demo.edi"
        n = ED.orders_importieren(datei.read_text(encoding="utf-8"), datei.name, vt, preise_uebernehmen=True)
        if n.auftrag_id:
            a_web = S.auftrag_bestaetigen(n.auftrag, vt)
            ED.ordrsp_erzeugen(a_web)
            lf_web = liefern(a_web, paletten="1", packstuecke=2)
            ED.desadv_erzeugen(lf_web)
        else:
            self.stdout.write(self.style.WARNING(f"EDIFACT-Demo-Import fehlgeschlagen: {n.fehler}"))
            lf_web = None

        # Touren je Region zum nächsten Liefertag bilden; Bayern-Tour verladen, Stuttgart freigegeben
        for region in Region.objects.all():
            VS.touren_bilden(VS.naechster_liefertag(region, heute), lg, regionen=[region])
        for tour in Tour.objects.select_related("region"):
            if tour.region.code == "BAYERN":
                VS.tour_verladen(tour, lg)
            elif tour.region.code == "STGT":
                VS.tour_freigeben(tour, lg)

        # Rechnungen festschreiben (→ ZUGFeRD-PDF, Fibu-Buchung, OP) und INVOIC für Weber
        S.rechnung_erstellen([lf_hyd], vt)
        S.rechnung_erstellen([lf_mue], vt)
        if lf_web:
            ED.invoic_erzeugen(S.rechnung_erstellen([lf_web], vt))
