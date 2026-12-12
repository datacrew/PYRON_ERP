from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Artikel, Geschaeftspartner

from .models import AchtDReport, EmpbMerkmal, Erstmusterbericht, Kalibrierung, Pruefmittel
from .services import ACHTD_KOPFFELDER, ACHTD_TEXTFELDER, EMPB_KOPFFELDER, MERKMAL_FELDER


def _benutzer():
    return get_user_model().objects.filter(is_active=True).order_by("username")


def _querysets(form):
    f = form.fields
    if "verantwortlich" in f:
        f["verantwortlich"].queryset = _benutzer()
    for name in ("teamleiter", "pruefer"):
        if name in f:
            f[name].queryset = _benutzer()
    if "partner" in f:
        f["partner"].queryset = Geschaeftspartner.objects.filter(aktiv=True).order_by("name")
    if "artikel" in f:
        f["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
    if "pruefmittel" in f:
        f["pruefmittel"].queryset = Pruefmittel.objects.filter(status=Pruefmittel.Status.AKTIV).order_by("nummer")
    if "abweichung" in f:
        from apps.qualitaet.models import Abweichung
        f["abweichung"].queryset = Abweichung.objects.select_related("lieferant").order_by("-pk")
    if "rueckgabe" in f:
        from apps.rma.models import Rueckgabe
        f["rueckgabe"].queryset = Rueckgabe.objects.select_related("kunde").order_by("-pk")


class PruefmittelForm(ErpModelForm):
    feldhilfen = {"nummer": "Leer lassen – die Nummer wird aus dem Nummernkreis vergeben.",
                  "standort": "Ausgabestelle, Messraum oder Arbeitsplatz."}

    class Meta:
        model = Pruefmittel
        fields = ["nummer", "bezeichnung", "art", "hersteller", "typ", "seriennummer", "messbereich", "standort",
                  "verantwortlich", "intervall_monate", "warn_tage", "extern", "naechste_faelligkeit", "bemerkung"]
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _querysets(self)
        self.fields["nummer"].required = False
        if self.instance.pk:
            self.fields["nummer"].disabled = True
            if self.instance.letzte_kalibrierung:
                # Fälligkeit ergibt sich dann aus der Kalibrierung
                del self.fields["naechste_faelligkeit"]


class KalibrierForm(ErpForm):
    datum = forms.DateField(label="Kalibriert am", initial=timezone.localdate)
    ergebnis = forms.ChoiceField(label="Ergebnis", choices=Kalibrierung.Ergebnis.choices)
    durchgefuehrt_von = forms.CharField(label="Durchgeführt von (Name / Dienstleister)", max_length=150)
    zertifikat_nr = forms.CharField(label="Zertifikat-/Kalibrierschein-Nr.", max_length=80, required=False)
    normal = forms.CharField(label="Verwendetes Normal / Referenz", max_length=150, required=False)
    messwerte = forms.CharField(label="Messwerte / Abweichungen", required=False,
                                widget=forms.Textarea(attrs={"rows": 3}))
    bemerkung = forms.CharField(label="Bemerkung", required=False, widget=forms.Textarea(attrs={"rows": 2}))


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)


class AchtDNeuForm(ErpModelForm):
    class Meta:
        model = AchtDReport
        fields = ["titel", "art", "abweichung", "rueckgabe", "partner", "artikel", "referenz", "teamleiter",
                  "zieltermin"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _querysets(self)
        self.fields["titel"].required = False
        self.fields["titel"].help_text = "Leer lassen, um den Titel aus der Reklamation zu übernehmen."


class AchtDForm(ErpModelForm):
    class Meta:
        model = AchtDReport
        fields = list(ACHTD_KOPFFELDER) + list(ACHTD_TEXTFELDER)
        widgets = {f: forms.Textarea(attrs={"rows": 3}) for f in ACHTD_TEXTFELDER}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _querysets(self)


class EmpbForm(ErpModelForm):
    class Meta:
        model = Erstmusterbericht
        fields = list(EMPB_KOPFFELDER)
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _querysets(self)


class MerkmalForm(ErpModelForm):
    ergebnis_attributiv = forms.ChoiceField(label="Ergebnis (nur attributiv)", required=False,
                                            choices=[("", "– offen –"), (EmpbMerkmal.Ergebnis.IO, "i. O."),
                                                     (EmpbMerkmal.Ergebnis.NIO, "n. i. O.")])

    class Meta:
        model = EmpbMerkmal
        fields = list(MERKMAL_FELDER)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _querysets(self)
        if self.instance.pk and self.instance.art == EmpbMerkmal.Art.ATTRIBUTIV:
            self.fields["ergebnis_attributiv"].initial = (self.instance.ergebnis
                                                          if self.instance.ergebnis != "OFFEN" else "")

    def daten(self):
        d = {k: self.cleaned_data.get(k) for k in MERKMAL_FELDER}
        for k in ("merkmal", "einheit", "vorgabe", "befund"):
            d[k] = d[k] or ""
        return d, (self.cleaned_data.get("ergebnis_attributiv") or None)


class EntscheidungForm(ErpForm):
    entscheidung = forms.ChoiceField(label="Entscheidung", choices=Erstmusterbericht.Entscheidung.choices)
    begruendung = forms.CharField(label="Begründung / Auflagen", required=False,
                                  widget=forms.Textarea(attrs={"rows": 3}),
                                  help_text="Pflicht bei „bedingt freigegeben“ und „abgelehnt“.")
