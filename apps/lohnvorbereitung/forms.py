from datetime import timedelta

from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Mitarbeiter

from .models import ERFASSUNGSFELDER, Erfassung, Exportprofil, Lohnart, Lohnperiode, Mindestlohnsatz


class MonatsFeld(forms.DateField):
    """Eingabe „Monat“ als <input type="month"> (JJJJ-MM) → erster Tag des Monats."""

    widget = forms.DateInput(attrs={"type": "month"}, format="%Y-%m")
    input_formats = ["%Y-%m", "%m.%Y", "%Y-%m-%d", "%d.%m.%Y"]

    def to_python(self, value):
        tag = super().to_python(value)
        return tag.replace(day=1) if tag else tag


class PeriodeForm(ErpForm):
    monat = MonatsFeld(label="Monat", help_text="Abrechnungsmonat (je Monat eine Periode; Korrekturen über Versionen).")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            heute = timezone.localdate().replace(day=1)
            vormonat = (heute - timedelta(days=1)).replace(day=1)
            self.initial.setdefault("monat", vormonat)


class PeriodeFilterForm(ErpForm):
    status = forms.ChoiceField(label="Status", required=False,
                               choices=[("", "alle")] + list(Lohnperiode.Status.choices))
    jahr = forms.IntegerField(label="Jahr", required=False, min_value=2000, max_value=2100)


class VermerkForm(ErpForm):
    vermerk = forms.CharField(label="Klärungsvermerk", max_length=500, required=False,
                              widget=forms.Textarea(attrs={"rows": 2}),
                              help_text="Pflicht bei Mindestlohnunterschreitung, z. B. „Aufstockung im Lohnbüro "
                                        "beauftragt“ oder „Zeitbuchung korrigiert, neu ermitteln“.")


class KorrekturForm(ErpForm):
    grund = forms.CharField(label="Grund der Korrektur", max_length=300,
                            help_text="z. B. „Nachträglich genehmigter Urlaub 12.–14.“ – wird protokolliert.")


class UebergabeForm(ErpForm):
    profil = forms.ModelChoiceField(label="Exportprofil", queryset=Exportprofil.objects.filter(aktiv=True))
    bestaetigt = forms.BooleanField(
        label="Ich habe die angezeigten Übergabedaten geprüft und gebe sie zur Übermittlung an das Lohnbüro frei.",
        required=False)
    bestaetigung = forms.CharField(label="Vermerk zur Übergabe", max_length=300, required=False,
                                   help_text="Optional, z. B. Empfänger oder Übermittlungsweg.")


class MindestlohnForm(ErpModelForm):
    feldhilfen = {"gueltig_ab": "Neue Sätze vor Beginn des Abrechnungszeitraums eintragen und freigeben lassen.",
                  "betrag": "Bruttobetrag je Zeitstunde."}

    class Meta:
        model = Mindestlohnsatz
        fields = ["gueltig_ab", "betrag", "quelle", "bemerkung"]
        widgets = {"gueltig_ab": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class LohnartForm(ErpModelForm):
    feldhilfen = {"code": "Interner Kurzname, z. B. ERSCHWERNIS.",
                  "anrechenbar_begruendung": "Pflicht, wenn eine Zulage auf den Mindestlohn angerechnet wird "
                                             "(fachliche Grundlage, z. B. Rechtsprechung oder Betriebsvereinbarung)."}

    class Meta:
        model = Lohnart
        fields = ["code", "bezeichnung", "kategorie", "einheit", "zuschlag_prozent", "anrechenbar",
                  "anrechenbar_begruendung", "export_schluessel", "aktiv", "bemerkung"]


class ErfassungForm(ErpModelForm):
    monat = MonatsFeld(label="Monat")

    class Meta:
        model = Erfassung
        fields = ERFASSUNGSFELDER

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mitarbeiter"].queryset = Mitarbeiter.objects.filter(aktiv=True).order_by(
            "nachname", "vorname", "personalnummer")
        self.fields["lohnart"].queryset = Lohnart.objects.filter(kategorie=Lohnart.Kategorie.PRAEMIE, aktiv=True)
        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("monat", timezone.localdate().replace(day=1))
