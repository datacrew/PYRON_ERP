from datetime import timedelta

from django import forms
from django.utils import timezone

from apps.anlagen.models import Anlage
from apps.core.forms import ErpForm, ErpModelForm
from apps.lager.models import Lagerort, Lagerplatz
from apps.produktion.models import FAArbeitsgang, Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel, Geschaeftspartner

from .models import Reservierung, Werkzeug
from .services import STAMMFELDER

DATUM = {"widget": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


def _arbeitsplaetze():
    return Arbeitsplatz.objects.filter(aktiv=True).order_by("code")


class WerkzeugForm(ErpModelForm):
    """Stammdaten. Einsatzort, Zustand und Status ändern sich nur über die Aktionen (Protokoll)."""

    feldhilfen = {"nummer": "Leer = nächste Nummer aus dem Nummernkreis „WERKZEUG“ (WZ-00001 …)."}

    class Meta:
        model = Werkzeug
        fields = ["nummer", *STAMMFELDER]
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["nummer"]
        else:
            self.fields["nummer"].required = False
        self.fields["artikel"].queryset = (Artikel.objects.filter(aktiv=True, art=Artikel.Art.WERKZEUG)
                                           .order_by("artikelnummer"))
        self.fields["erzeugnis"].queryset = (Artikel.objects.filter(aktiv=True)
                                             .exclude(art=Artikel.Art.WERKZEUG).order_by("artikelnummer"))
        self.fields["eigentuemer"].queryset = Geschaeftspartner.objects.order_by("name")
        self.fields["anlage"].queryset = Anlage.objects.filter(status=Anlage.Status.AKTIV).order_by("inventarnummer")
        self.fields["lagerort"].queryset = Lagerort.objects.order_by("code")
        self.fields["lagerplatz"].queryset = Lagerplatz.objects.select_related("lagerort").order_by(
            "lagerort__code", "code")

    def clean_nummer(self):
        nummer = (self.cleaned_data.get("nummer") or "").strip()
        if nummer and Werkzeug.objects.filter(nummer=nummer).exists():
            raise forms.ValidationError("Diese Werkzeugnummer ist bereits vergeben.")
        return nummer

    def clean(self):
        daten = super().clean()
        platz, ort = daten.get("lagerplatz"), daten.get("lagerort")
        if platz and ort and platz.lagerort_id != ort.pk:
            self.add_error("lagerplatz", "Der Lagerplatz gehört nicht zum gewählten Lagerort.")
        return daten


class FilterForm(ErpForm):
    q = forms.CharField(label="Suche", required=False, max_length=80,
                        widget=forms.TextInput(attrs={"placeholder": "Nummer, Bezeichnung, Seriennr. …",
                                                      "autofocus": False, "inputmode": "search"}))
    art = forms.ChoiceField(label="Art", required=False, choices=[("", "Alle"), *Werkzeug.Art.choices])
    ort = forms.ChoiceField(label="Einsatzort", required=False, choices=[("", "Alle"), *Werkzeug.Ort.choices])
    zustand = forms.ChoiceField(label="Zustand", required=False, choices=[("", "Alle"), *Werkzeug.Zustand.choices])
    status = forms.ChoiceField(label="Status", required=False,
                               choices=[("", "Aktiv und gesperrt"), *Werkzeug.Status.choices, ("alle", "Alle")])


class ZeitraumForm(ErpForm):
    von = forms.DateField(label="Von", required=False, **DATUM)
    bis = forms.DateField(label="Bis", required=False, **DATUM)
    q = forms.CharField(label="Suche", required=False, max_length=80)
    art = forms.ChoiceField(label="Art", required=False, choices=[("", "Alle"), *Werkzeug.Art.choices])

    MAX_TAGE = 92

    def zeitraum(self):
        heute = timezone.localdate()
        d = self.cleaned_data if self.is_bound and self.is_valid() else {}
        von = d.get("von") or heute
        bis = d.get("bis") or von + timedelta(days=13)
        if bis < von:
            bis = von
        return von, min(bis, von + timedelta(days=self.MAX_TAGE))


class _AuftragMixin:
    def _auftrag_lesen(self, daten):
        nummer = (daten.get("auftrag") or "").strip()
        daten["auftrag"], daten["arbeitsgang"] = None, None
        if not nummer:
            if daten.get("ag_position"):
                self.add_error("ag_position", "Arbeitsgang nur zusammen mit einem Fertigungsauftrag.")
            return
        fa = Fertigungsauftrag.objects.filter(nummer__iexact=nummer).first()
        if fa is None:
            self.add_error("auftrag", f"Fertigungsauftrag „{nummer}“ nicht gefunden.")
            return
        daten["auftrag"] = fa
        if daten.get("ag_position"):
            ag = (FAArbeitsgang.objects.filter(auftrag=fa, position=daten["ag_position"])
                  .select_related("arbeitsplatz").first())
            if ag is None:
                self.add_error("ag_position", f"Arbeitsgang {daten['ag_position']} gibt es im Auftrag {fa.nummer} "
                                              f"nicht.")
            daten["arbeitsgang"] = ag


class ReservierungForm(_AuftragMixin, ErpForm):
    auftrag = forms.CharField(label="Fertigungsauftrag (Nummer)", required=False, max_length=30)
    ag_position = forms.IntegerField(label="Arbeitsgang (AG-Nr.)", required=False, min_value=1)
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", queryset=Arbeitsplatz.objects.none(),
                                          required=False, help_text="Leer = Arbeitsplatz des Arbeitsgangs.")
    von = forms.DateField(label="Von", initial=timezone.localdate, **DATUM)
    bis = forms.DateField(label="Bis", initial=timezone.localdate, **DATUM)
    zweck = forms.CharField(label="Zweck / Bemerkung", required=False, max_length=300,
                            help_text="Pflicht ohne Fertigungsauftrag (z. B. Musterteile, Versuch).")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitsplatz"].queryset = _arbeitsplaetze()

    def clean(self):
        daten = super().clean()
        self._auftrag_lesen(daten)
        if daten.get("von") and daten.get("bis") and daten["bis"] < daten["von"]:
            self.add_error("bis", "Das Ende liegt vor dem Beginn.")
        if daten.get("auftrag") is None and not self.errors and not (daten.get("zweck") or "").strip():
            self.add_error("zweck", "Ohne Fertigungsauftrag bitte einen Zweck angeben.")
        return daten


class ReservierungAendernForm(ErpForm):
    von = forms.DateField(label="Von", **DATUM)
    bis = forms.DateField(label="Bis", **DATUM)
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", queryset=Arbeitsplatz.objects.none(),
                                          required=False)
    zweck = forms.CharField(label="Zweck / Bemerkung", required=False, max_length=300)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitsplatz"].queryset = _arbeitsplaetze()


class ReservierungFilterForm(ErpForm):
    status = forms.ChoiceField(label="Status", required=False,
                               choices=[("", "Aktiv (reserviert/ausgegeben)"), *Reservierung.Status.choices,
                                        ("alle", "Alle")])
    auftrag = forms.CharField(label="Fertigungsauftrag", required=False, max_length=30)
    q = forms.CharField(label="Werkzeug", required=False, max_length=80)


class AusgabeForm(ErpForm):
    arbeitsplatz = forms.ModelChoiceField(label="An Arbeitsplatz", queryset=Arbeitsplatz.objects.none(),
                                          required=False, help_text="Leer = Arbeitsplatz der Reservierung.")
    reservierung = forms.ModelChoiceField(label="Reservierung", queryset=Reservierung.objects.none(),
                                          required=False, empty_label="ohne Reservierung")

    def __init__(self, *args, werkzeug=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitsplatz"].queryset = _arbeitsplaetze()
        if werkzeug is not None:
            qs = (Reservierung.objects.filter(werkzeug=werkzeug, status=Reservierung.Status.RESERVIERT)
                  .select_related("auftrag", "arbeitsgang").order_by("von"))
            self.fields["reservierung"].queryset = qs
            self.fields["reservierung"].label_from_instance = (
                lambda r: f"{r.bezug_text} ({r.von:%d.%m.}–{r.bis:%d.%m.%Y})")


class UmsetzenForm(ErpForm):
    arbeitsplatz = forms.ModelChoiceField(label="Neuer Arbeitsplatz", queryset=Arbeitsplatz.objects.none())
    text = forms.CharField(label="Bemerkung", required=False, max_length=300)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitsplatz"].queryset = _arbeitsplaetze()


class ExternForm(ErpForm):
    ort_extern = forms.CharField(label="Externer Ort / Dienstleister", max_length=150)
    zustand = forms.ChoiceField(label="Zustand", required=False,
                                choices=[("", "unverändert"), *Werkzeug.Zustand.choices])
    text = forms.CharField(label="Bemerkung", required=False, max_length=300)


class RueckgabeForm(ErpForm):
    zustand = forms.ChoiceField(label="Zustand bei Rückgabe", required=False,
                                choices=[("", "unverändert"), *Werkzeug.Zustand.choices])
    nutzung = forms.DecimalField(label="Nutzung seit Ausgabe", required=False, min_value=0, max_digits=14,
                                 decimal_places=2,
                                 help_text="z. B. Hübe/Stück – wird auf den Standzeitzähler der Instandhaltung "
                                           "gebucht.")
    text = forms.CharField(label="Bemerkung", required=False, max_length=300)
    stoerung = forms.BooleanField(label="Störung an die Instandhaltung melden", required=False)

    def clean(self):
        daten = super().clean()
        if daten.get("stoerung") and not (daten.get("text") or "").strip():
            self.add_error("text", "Bitte die Störung in der Bemerkung beschreiben.")
        return daten


class ZustandForm(ErpForm):
    zustand = forms.ChoiceField(label="Neuer Zustand", choices=Werkzeug.Zustand.choices)
    text = forms.CharField(label="Bemerkung", required=False, max_length=300)


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)


class StoerungForm(ErpForm):
    beschreibung = forms.CharField(label="Was ist passiert?", max_length=2000,
                                   widget=forms.Textarea(attrs={"rows": 3}))
