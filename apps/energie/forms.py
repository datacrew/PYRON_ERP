from datetime import timedelta
from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.anlagen.models import Anlage
from apps.core.forms import ErpForm, ErpModelForm
from apps.produktion.models import Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz

from .models import Erfassung, Medium, Messstelle

E = Erfassung
#: Erfassungsarten der Oberfläche (Parameter ``art``)
ARTEN = {
    "menge": "Verbrauch erfassen",
    "ablesung": "Zählerstand ablesen",
    "berechnung": "Verbrauch aus Nennleistung berechnen",
}
#: Datenquellen bei direkter Mengeneingabe (Zählerablesung/Berechnung haben eigene Formulare)
QUELLEN_MENGE = [(q.value, q.label) for q in (E.Datenquelle.MESSGERAET, E.Datenquelle.RECHNUNG,
                                               E.Datenquelle.SCHAETZUNG)]


def auftraege():
    return (Fertigungsauftrag.objects.exclude(status__in=[Fertigungsauftrag.Status.ENTWURF,
                                                          Fertigungsauftrag.Status.STORNIERT])
            .select_related("artikel").order_by("-pk"))


class MediumForm(ErpModelForm):
    class Meta:
        model = Medium
        fields = ["code", "bezeichnung", "einheit", "preis_je_einheit", "beschreibung", "reihenfolge", "aktiv"]


class MessstelleForm(ErpModelForm):
    class Meta:
        model = Messstelle
        fields = ["code", "bezeichnung", "medium", "arbeitsplatz", "anlage", "standort", "zaehlernummer", "faktor",
                  "externe_kennung", "bemerkung", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["medium"].queryset = Medium.objects.filter(aktiv=True) | Medium.objects.filter(
            pk=self.instance.medium_id or 0)
        self.fields["arbeitsplatz"].queryset = Arbeitsplatz.objects.filter(aktiv=True).order_by("code")
        self.fields["arbeitsplatz"].label_from_instance = lambda ap: f"{ap.code} {ap.bezeichnung}"
        self.fields["anlage"].queryset = Anlage.objects.order_by("inventarnummer")
        self.fields["anlage"].label_from_instance = lambda a: f"{a.inventarnummer} {a.bezeichnung}"


class ErfassungForm(ErpForm):
    """Eine Verbrauchserfassung. Angezeigt werden nur die Felder der gewählten Erfassungsart."""

    messstelle = forms.ModelChoiceField(Messstelle.objects.none(), label="Messstelle", required=False)
    medium = forms.ModelChoiceField(Medium.objects.none(), label="Medium", required=False)
    stand_alt = forms.DecimalField(label="Zählerstand alt", max_digits=16, decimal_places=4, required=False,
                                   help_text="Leer = neuer Stand der letzten Ablesung dieser Messstelle.")
    stand_neu = forms.DecimalField(label="Zählerstand neu", max_digits=16, decimal_places=4, required=False)
    menge = forms.DecimalField(label="Verbrauch", max_digits=16, decimal_places=4, required=False,
                               min_value=Decimal("0.0001"))
    leistung_kw = forms.DecimalField(label="Nennleistung (kW)", max_digits=12, decimal_places=3, required=False,
                                     help_text="Typenschild bzw. Herstellerangabe.")
    laufzeit_h = forms.DecimalField(label="Laufzeit (h)", max_digits=12, decimal_places=2, required=False)
    lastfaktor = forms.DecimalField(label="Lastfaktor (%)", max_digits=5, decimal_places=1, required=False,
                                    initial=Decimal(100), help_text="Mittlere Auslastung der Nennleistung; leer = 100 %.")
    datenquelle = forms.ChoiceField(label="Datenquelle", choices=QUELLEN_MENGE, required=False)
    von = forms.DateField(label="Zeitraum von", required=False,
                          help_text="Leer = Tag nach der letzten Ablesung bzw. gleich „bis“.")
    bis = forms.DateField(label="Zeitraum bis")
    auftrag = forms.ModelChoiceField(Fertigungsauftrag.objects.none(), label="Fertigungsauftrag", required=False)
    arbeitsplatz = forms.ModelChoiceField(Arbeitsplatz.objects.none(), label="Arbeitsplatz", required=False)
    anlage = forms.ModelChoiceField(Anlage.objects.none(), label="Anlage", required=False)
    zuordnung = forms.ChoiceField(label="Zuordnungsmethode",
                                  choices=[(z.value, z.label) for z in (E.Zuordnung.DIREKT, E.Zuordnung.PAUSCHAL)],
                                  initial=E.Zuordnung.DIREKT)
    geschaetzt = forms.BooleanField(label="Wert ist geschätzt", required=False)
    schaetzgrundlage = forms.CharField(label="Schätz-/Berechnungsgrundlage", max_length=300, required=False,
                                       help_text="Pflicht bei Schätzungen, z. B. „Vorjahreswert“, „Abschlagsrechnung“, "
                                                 "„Vergleichsmaschine“.")
    bemerkung = forms.CharField(label="Bemerkung", max_length=300, required=False)

    FELDER = {
        "menge": ["medium", "menge", "datenquelle", "messstelle", "von", "bis", "auftrag", "arbeitsplatz", "anlage",
                  "zuordnung", "geschaetzt", "schaetzgrundlage", "bemerkung"],
        "ablesung": ["messstelle", "stand_alt", "stand_neu", "von", "bis", "auftrag", "arbeitsplatz", "anlage",
                     "zuordnung", "bemerkung"],
        "berechnung": ["medium", "leistung_kw", "laufzeit_h", "lastfaktor", "von", "bis", "auftrag", "arbeitsplatz",
                       "anlage", "zuordnung", "schaetzgrundlage", "bemerkung"],
    }

    def __init__(self, *args, art, **kwargs):
        super().__init__(*args, **kwargs)
        self.art = art
        for name in list(self.fields):
            if name not in self.FELDER[art]:
                del self.fields[name]
        heute = timezone.localdate()
        self.fields["bis"].initial = heute
        if "medium" in self.fields:
            qs = Medium.objects.filter(aktiv=True)
            if art == "berechnung":
                qs = qs.filter(einheit__in=["kWh", "MWh"])
            self.fields["medium"].queryset = qs
            self.fields["medium"].required = True
        if "messstelle" in self.fields:
            self.fields["messstelle"].queryset = Messstelle.objects.filter(aktiv=True).select_related("medium")
            self.fields["messstelle"].label_from_instance = lambda m: f"{m.code} {m.bezeichnung} ({m.medium.einheit})"
            if art == "ablesung":
                self.fields["messstelle"].required = True
                self.fields["stand_neu"].required = True
                self.fields["messstelle"].help_text = "Bezug (Arbeitsplatz/Anlage) wird aus der Messstelle übernommen, " \
                                                      "wenn unten nichts gewählt ist."
            else:
                self.fields["messstelle"].help_text = "Optional: Messstelle, an der gemessen wurde."
        if "menge" in self.fields:
            self.fields["menge"].required = True
            self.fields["von"].initial = heute - timedelta(days=heute.day - 1)
        if "schaetzgrundlage" in self.fields and art == "berechnung":
            self.fields["schaetzgrundlage"].label = "Ergänzende Grundlage (optional)"
            self.fields["schaetzgrundlage"].help_text = "Die Berechnungsformel wird automatisch als Grundlage " \
                                                        "festgehalten; Berechnungen gelten immer als Schätzung."
        if art == "berechnung":
            self.fields["leistung_kw"].required = self.fields["laufzeit_h"].required = True
        self.fields["auftrag"].queryset = auftraege()
        self.fields["auftrag"].label_from_instance = lambda fa: f"{fa.nummer} – {fa.artikel.artikelnummer}"
        self.fields["arbeitsplatz"].queryset = Arbeitsplatz.objects.filter(aktiv=True).order_by("code")
        self.fields["arbeitsplatz"].label_from_instance = lambda ap: f"{ap.code} {ap.bezeichnung}"
        self.fields["anlage"].queryset = Anlage.objects.order_by("inventarnummer")
        self.fields["anlage"].label_from_instance = lambda a: f"{a.inventarnummer} {a.bezeichnung}"

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „Von“ liegen.")
        return daten

    def gewaehlte_quelle(self):
        if self.art == "ablesung":
            return E.Datenquelle.ZAEHLER
        if self.art == "berechnung":
            return E.Datenquelle.BERECHNUNG
        return self.cleaned_data.get("datenquelle") or E.Datenquelle.MESSGERAET


class AufteilungForm(ErpForm):
    methode = forms.ChoiceField(label="Aufteilungsmethode",
                                choices=[(z.value, z.label) for z in (E.Zuordnung.LAUFZEIT, E.Zuordnung.MENGE,
                                                                      E.Zuordnung.MANUELL)])
