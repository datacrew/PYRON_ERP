from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Arbeitsplatz, Mitarbeiter

from .models import NACHWEISFELDER, SCHULUNGSFELDER, Nachweis, Qualifikation, Schulung, Teilnahme


class MatrixFilterForm(ErpForm):
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", required=False,
                                          queryset=Arbeitsplatz.objects.filter(aktiv=True).order_by("code"))
    team = forms.ModelChoiceField(label="Team", required=False, queryset=None)
    datum = forms.DateField(label="Stichtag", required=False)
    q = forms.CharField(label="Suche", required=False, max_length=60)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.personal.models import Team

        self.fields["team"].queryset = Team.objects.filter(aktiv=True)
        self.fields["team"].help_text = "Team laut aktuellem Vertragsstand (Personal)."

    def werte(self):
        if not self.is_valid():
            return {"arbeitsplatz": None, "team": None, "datum": timezone.localdate(), "q": ""}
        d = self.cleaned_data
        return {"arbeitsplatz": d.get("arbeitsplatz"), "team": d.get("team"),
                "datum": d.get("datum") or timezone.localdate(), "q": (d.get("q") or "").strip()}


class FristenForm(ErpForm):
    tage = forms.IntegerField(label="Vorlauf (Tage)", min_value=1, max_value=730, required=False,
                              help_text="Leer = Vorlauf der jeweiligen Qualifikation.")
    qualifikation = forms.ModelChoiceField(label="Qualifikation", required=False,
                                           queryset=Qualifikation.objects.filter(aktiv=True))


class NachweisForm(ErpModelForm):
    datei = forms.FileField(label="Nachweisdatei", required=False,
                            help_text="Optional: Scan der Bescheinigung (PDF/Bild, höchstens 20 MB). Mit der Freigabe "
                                      "unveränderlich.")
    feldhilfen = {
        "gueltig_ab": "Ab diesem Tag gilt der Nachweis (meist das Erwerbsdatum).",
        "quelle": "Woraus ergibt sich der Nachweis? Wird mit der Freigabe unveränderlich gespeichert.",
    }

    class Meta:
        model = Nachweis
        fields = ["mitarbeiter", "qualifikation"] + NACHWEISFELDER
        widgets = {"bemerkung": forms.TextInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inst = self.instance
        if inst.pk or inst.korrektur_von_id:
            del self.fields["mitarbeiter"]
            del self.fields["qualifikation"]
        else:
            self.fields["mitarbeiter"].queryset = Mitarbeiter.objects.filter(aktiv=True).order_by("nachname", "vorname")
            self.fields["qualifikation"].queryset = Qualifikation.objects.filter(aktiv=True)
        if inst.art == Nachweis.Art.WIDERRUF:
            for f in ("quelle", "erworben_am", "gueltig_bis", "datei"):
                self.fields.pop(f, None)
            self.fields["gueltig_ab"].label = "Widerruf wirksam ab"
            self.fields["gueltig_ab"].help_text = "Ab diesem Tag gilt der Nachweis nicht mehr."
            self.fields["quelle_text"].label = "Grund des Widerrufs"
            self.fields["quelle_text"].required = True
        elif inst.art == Nachweis.Art.KORREKTUR:
            self.fields["quelle"].disabled = True
            self.fields["quelle_text"].label = "Korrekturgrund"
            self.fields["quelle_text"].required = True
            self.fields["gueltig_bis"].help_text = "Leer = unbefristet."
        else:
            self.fields["gueltig_bis"].required = False

    def clean(self):
        daten = super().clean()
        ab, bis = daten.get("gueltig_ab"), daten.get("gueltig_bis")
        if ab and bis and bis < ab:
            self.add_error("gueltig_bis", "„Gültig bis“ darf nicht vor „gültig ab“ liegen.")
        return daten


class SchulungForm(ErpModelForm):
    teilnehmer = forms.ModelMultipleChoiceField(
        label="Teilnehmende", required=False, queryset=Mitarbeiter.objects.none(),
        widget=forms.SelectMultiple(attrs={"size": 12}),
        help_text="Mehrfachauswahl mit Strg/Cmd. Bis zum Abschluss änderbar.")
    feldhilfen = {"qualifikation": "Welche Qualifikation bzw. Unterweisung wird mit erfolgreicher Teilnahme "
                                   "nachgewiesen?",
                  "termin": "Tag der Schulung; der Nachweis gilt ab diesem Tag."}

    class Meta:
        model = Schulung
        fields = SCHULUNGSFELDER
        widgets = {"inhalt": forms.Textarea(attrs={"rows": 4}), "bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["qualifikation"].queryset = Qualifikation.objects.filter(aktiv=True)
        ma = Mitarbeiter.objects.filter(aktiv=True)
        if self.instance.pk:
            ma = ma | Mitarbeiter.objects.filter(schulungsteilnahmen__schulung=self.instance)
        self.fields["teilnehmer"].queryset = ma.distinct().order_by("nachname", "vorname")
        if self.instance.pk and not self.is_bound:
            self.initial["teilnehmer"] = list(self.instance.teilnahmen.values_list("mitarbeiter_id", flat=True))


class AbschlussForm(ErpForm):
    """Ergebnis je Teilnahme – Felder ``ergebnis_<pk>`` (Standard: erfolgreich)."""

    AUSWAHL = [(Teilnahme.Ergebnis.ERFOLGREICH, Teilnahme.Ergebnis.ERFOLGREICH.label),
               (Teilnahme.Ergebnis.NICHT_BESTANDEN, Teilnahme.Ergebnis.NICHT_BESTANDEN.label),
               (Teilnahme.Ergebnis.NICHT_ERSCHIENEN, Teilnahme.Ergebnis.NICHT_ERSCHIENEN.label)]

    def __init__(self, *args, teilnahmen=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.teilnahmen = list(teilnahmen)
        for t in self.teilnahmen:
            self.fields[f"ergebnis_{t.pk}"] = forms.ChoiceField(label=str(t.mitarbeiter), choices=self.AUSWAHL,
                                                                initial=Teilnahme.Ergebnis.ERFOLGREICH)
        self._bootstrap()

    def zeilen(self):
        return [(t, self[f"ergebnis_{t.pk}"]) for t in self.teilnahmen]

    def ergebnisse(self):
        return {t.pk: self.cleaned_data[f"ergebnis_{t.pk}"] for t in self.teilnahmen}


class AbsageForm(ErpForm):
    grund = forms.CharField(label="Grund der Absage", max_length=200)
