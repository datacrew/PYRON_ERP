from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Artikel, Geschaeftspartner

from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus

FELDHILFEN = {
    "titel": "Kurz und eindeutig, z. B. „Maßabweichung Bohrung Ø 8 außerhalb Toleranz“.",
    "artikel": "Betroffener Artikel (wird bei Anlage aus einem Wareneingang automatisch übernommen).",
    "menge_betroffen": "Fehlerhafte bzw. abweichende Menge – Grundlage der ppm-Kennzahl.",
    "lieferant_referenz": "Aktenzeichen/Reklamationsnummer, unter der der Lieferant den Fall führt.",
    "erkannt_am": "Datum der Feststellung – entscheidet über den Bewertungszeitraum.",
}


class AbweichungForm(ErpModelForm):
    """Erfassen bzw. Bearbeiten einer Abweichung (Progressive Disclosure: 8D-Felder erst nach Anlage)."""

    feldhilfen = FELDHILFEN

    class Meta:
        model = Abweichung
        fields = ["lieferant", "art", "schwere", "titel", "beschreibung", "artikel", "menge_betroffen", "einheit",
                  "forderung", "erkannt_am", "frist_antwort", "lieferant_referenz", "sofortmassnahme", "kosten",
                  "gutschrift"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 3}),
                   "sofortmassnahme": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, gesperrt_lieferant=False, **kwargs):
        super().__init__(*args, **kwargs)
        if "lieferant" in self.fields:
            self.fields["lieferant"].queryset = Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name")
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
        self.fields["artikel"].required = False
        if gesperrt_lieferant and "lieferant" in self.fields:
            # aus Wareneingang/Bestellung abgeleitet – nicht änderbar
            self.fields["lieferant"].disabled = True


class AbweichungBearbeitenForm(AbweichungForm):
    """Alle bearbeitbaren Felder inkl. 8D-Bericht (D3–D8)."""

    class Meta(AbweichungForm.Meta):
        fields = ["art", "schwere", "titel", "beschreibung", "artikel", "menge_betroffen", "einheit", "forderung",
                  "erkannt_am", "frist_antwort", "lieferant_referenz", "sofortmassnahme", "ursache",
                  "korrekturmassnahme", "vorbeugemassnahme", "wirksamkeit", "kosten", "gutschrift"]
        widgets = {f: forms.Textarea(attrs={"rows": 3}) for f in
                   ("beschreibung", "sofortmassnahme", "ursache", "korrekturmassnahme", "vorbeugemassnahme",
                    "wirksamkeit")}


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=250, required=False)


class LieferantenstatusForm(ErpModelForm):
    feldhilfen = {"grund": "Pflicht bei bedingter Freigabe oder Sperre; erscheint im Protokoll."}

    class Meta:
        model = Lieferantenstatus
        fields = ["status", "verschaerfte_pruefung", "grund", "naechste_pruefung"]


class FestschreibenForm(ErpForm):
    feldhilfen = {"bis": "Nur abgeschlossene Zeiträume (spätestens heute). Jeder Lieferant kann je Zeitraum nur "
                         "einmal festgeschrieben werden."}

    von = forms.DateField(label="Zeitraum von")
    bis = forms.DateField(label="Zeitraum bis")
    bemerkung = forms.CharField(label="Bemerkung", max_length=300, required=False)

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis"):
            if d["von"] > d["bis"]:
                self.add_error("bis", "„Bis“ muss nach „von“ liegen.")
            elif d["bis"] > timezone.localdate():
                self.add_error("bis", "Das Ende darf nicht in der Zukunft liegen.")
        return d


class ScorecardFilterForm(ErpForm):
    von = forms.DateField(label="Von", required=False)
    bis = forms.DateField(label="Bis", required=False)
    klasse = forms.ChoiceField(label="Klasse", required=False,
                               choices=[("", "Alle Klassen")] + list(Lieferantenbewertung.Klasse.choices))
    q = forms.CharField(label="Suche", required=False, max_length=100)

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis") and d["von"] > d["bis"]:
            self.add_error("bis", "„Bis“ muss nach „von“ liegen.")
        return d
