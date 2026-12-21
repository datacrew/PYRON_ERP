from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.kalkulation.models import Kostenstelle
from apps.stammdaten.models import Mitarbeiter

from .models import (ENTGELTFELDER, STAMMFELDER, UNTERLAGE_AENDERBAR, VERTRAGSFELDER, Arbeitszeitmodell, Lohngruppe,
                     Personalakte, Personalunterlage, Team, Vertragsstand)


class AkteForm(ErpModelForm):
    feldhilfen = {"notfallkontakt": "Name und Telefonnummer der im Notfall zu benachrichtigenden Person.",
                  "land": "ISO-Ländercode, z. B. DE, AT, PL."}

    class Meta:
        model = Personalakte
        fields = ["mitarbeiter"] + STAMMFELDER
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["mitarbeiter"]
        else:
            self.fields["mitarbeiter"].queryset = Mitarbeiter.objects.filter(personalakte__isnull=True)
            self.fields["mitarbeiter"].help_text = ("Mitarbeiter aus dem Stamm (Stammdaten → Mitarbeiter); die "
                                                    "Personalnummer wird von dort übernommen.")

    def daten(self):
        return {f: self.cleaned_data.get(f) for f in STAMMFELDER}


class VertragsstandForm(ErpModelForm):
    feldhilfen = {
        "gueltig_ab": "Ab diesem Tag gilt der Stand; er gilt bis zum Tag vor dem nächsten Stand.",
        "quelle": "Woraus ergibt sich die Änderung? Wird mit dem Stand unveränderlich gespeichert.",
        "wochenstunden": "Vertragliche Wochenarbeitszeit; Grundlage der Mindestlohnprüfung bei Monatsgehalt.",
        "kostenstelle": "Kostenstelle aus der Kostenrechnung (Kalkulation → Kostenstellen).",
        "monatsgehalt": "Effektiver Stundenlohn = Monatsgehalt ÷ (Wochenstunden × 13/3).",
    }

    class Meta:
        model = Vertragsstand
        fields = VERTRAGSFELDER + ENTGELTFELDER
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, mit_entgelt=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitszeitmodell"].queryset = Arbeitszeitmodell.objects.filter(aktiv=True)
        self.fields["team"].queryset = Team.objects.filter(aktiv=True)
        self.fields["kostenstelle"].queryset = Kostenstelle.objects.filter(aktiv=True)
        if not mit_entgelt:
            for f in ENTGELTFELDER:
                del self.fields[f]
        else:
            self.fields["lohngruppe"].queryset = Lohngruppe.objects.filter(aktiv=True)
        inst = self.instance
        # bisher gewählte (inzwischen inaktive) Grunddaten bleiben auswählbar
        for feld, modell in (("arbeitszeitmodell", Arbeitszeitmodell), ("team", Team), ("kostenstelle", Kostenstelle),
                             ("lohngruppe", Lohngruppe)):
            wert = getattr(inst, f"{feld}_id", None)
            if wert and feld in self.fields:
                self.fields[feld].queryset = (self.fields[feld].queryset | modell.objects.filter(pk=wert)).distinct()
        if inst.korrektur_von_id:
            self.fields["art"].disabled = True
            self.fields["quelle_text"].required = True
            self.fields["quelle_text"].label = "Korrekturgrund / Beleg"

    def clean(self):
        daten = super().clean()
        art = daten.get("entgeltart")
        if "entgeltart" in self.fields:
            if art == Vertragsstand.Entgeltart.STUNDENLOHN and daten.get("stundenlohn") is None:
                self.add_error("stundenlohn", "Bitte den Stundenlohn angeben.")
            if art == Vertragsstand.Entgeltart.MONATSGEHALT and daten.get("monatsgehalt") is None:
                self.add_error("monatsgehalt", "Bitte das Monatsgehalt angeben.")
        return daten


class StichtagForm(ErpForm):
    datum = forms.DateField(label="Stichtag", required=False)
    bekannt_am = forms.DateField(label="Wissensstand am", required=False,
                                 help_text="Optional: zeigt den Stand so, wie er am Ende dieses Tages bekannt war "
                                           "(spätere Korrekturen bleiben unberücksichtigt).")

    def werte(self):
        heute = timezone.localdate()
        if not self.is_valid():
            return heute, None
        return self.cleaned_data.get("datum") or heute, self.cleaned_data.get("bekannt_am")


class UnterlageForm(ErpForm):
    kategorie = forms.ChoiceField(label="Kategorie", choices=Personalunterlage.Kategorie.choices)
    titel = forms.CharField(label="Titel", max_length=150)
    datei = forms.FileField(label="Datei", help_text="PDF, Bild oder Office-Dokument, höchstens 20 MB. "
                                                      "Die Datei ist nach dem Hochladen unveränderlich.")
    frist = forms.DateField(label="Frist / Ablaufdatum", required=False)
    aufbewahren_bis = forms.DateField(label="Aufbewahren bis", required=False,
                                      help_text="Leer = unbefristet; Löschen erst nach Ablauf möglich.")
    fuer_mitarbeiter = forms.BooleanField(label="Im Mitarbeiterbereich sichtbar", required=False)
    bemerkung = forms.CharField(label="Bemerkung", max_length=300, required=False)


class UnterlageAendernForm(ErpModelForm):
    class Meta:
        model = Personalunterlage
        fields = UNTERLAGE_AENDERBAR


class FristenForm(ErpForm):
    tage = forms.IntegerField(label="Vorlauf (Tage)", min_value=1, max_value=730, required=False, initial=60)
