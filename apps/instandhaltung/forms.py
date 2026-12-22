from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.anlagen.models import Anlage
from apps.core.forms import ErpForm, ErpModelForm
from apps.lager.models import Lagerort, Lagerplatz
from apps.stammdaten.models import Arbeitsplatz, Artikel

from apps.werkzeuge.models import Werkzeug

from .models import Prioritaet, Wartungsauftrag, Wartungsplan, WartungsplanTeil, Zaehler


def _arbeitsplaetze():
    return Arbeitsplatz.objects.filter(aktiv=True).order_by("code")


def _anlagen():
    return Anlage.objects.filter(status=Anlage.Status.AKTIV).order_by("inventarnummer")


def _werkzeuge():
    return Werkzeug.objects.exclude(status=Werkzeug.Status.AUSGEMUSTERT).order_by("nummer")


def _benutzer():
    return get_user_model().objects.filter(is_active=True).order_by("username")


class _ObjektMixin:
    """Arbeitsplatz, Anlage und/oder Werkzeug (P6 D2) – mindestens eines ist Pflicht."""

    def _objekt_felder(self):
        if "arbeitsplatz" in self.fields:
            self.fields["arbeitsplatz"].queryset = _arbeitsplaetze()
        if "anlage" in self.fields:
            self.fields["anlage"].queryset = _anlagen()
        if "werkzeug" in self.fields:
            self.fields["werkzeug"].queryset = _werkzeuge()

    def _objekt_pruefen(self, daten):
        if not (daten.get("arbeitsplatz") or daten.get("anlage") or daten.get("werkzeug")):
            raise forms.ValidationError("Bitte einen Arbeitsplatz (Maschine), eine Anlage oder ein Werkzeug angeben.")


class StoermeldungForm(_ObjektMixin, ErpForm):
    """Mobile Störmeldung (Werker): wenige, große Felder."""

    arbeitsplatz = forms.ModelChoiceField(label="Maschine / Arbeitsplatz", queryset=Arbeitsplatz.objects.none(),
                                          required=False)
    anlage = forms.ModelChoiceField(label="oder Anlage", queryset=Anlage.objects.none(), required=False)
    werkzeug = forms.ModelChoiceField(label="oder Werkzeug / Vorrichtung", queryset=Werkzeug.objects.none(),
                                      required=False)
    beschreibung = forms.CharField(label="Was ist passiert?", widget=forms.Textarea(attrs={"rows": 4}),
                                   max_length=4000)
    stillstand = forms.BooleanField(label="Maschine steht", required=False)
    prioritaet = forms.ChoiceField(label="Priorität", choices=Prioritaet.choices, initial=Prioritaet.MITTEL)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._objekt_felder()

    def clean(self):
        daten = super().clean()
        self._objekt_pruefen(daten)
        return daten


class ZaehlerstandForm(ErpForm):
    zaehler = forms.ModelChoiceField(label="Zähler", queryset=Zaehler.objects.none())
    stand = forms.DecimalField(label="Neuer Stand", max_digits=14, decimal_places=2, min_value=0)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["zaehler"].queryset = Zaehler.objects.filter(aktiv=True).select_related("arbeitsplatz", "anlage", "werkzeug")


class ZaehlerForm(_ObjektMixin, ErpModelForm):
    class Meta:
        model = Zaehler
        fields = ["bezeichnung", "einheit", "arbeitsplatz", "anlage", "werkzeug", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._objekt_felder()

    def clean(self):
        daten = super().clean()
        self._objekt_pruefen(daten)
        return daten


class WartungsplanForm(_ObjektMixin, ErpModelForm):
    feldhilfen = {
        "intervall_wert": "Zeitbasiert, z. B. 3 Monate. Leer lassen für rein zählerbasierte Pläne.",
        "intervall_zaehler": "Zählerbasiert, z. B. alle 500 Betriebsstunden. Bei beidem gilt: was zuerst eintritt.",
        "vorlauf_zaehler": "Auftrag entsteht schon so viele Einheiten vor dem Fälligkeitsstand.",
        "dauer_stunden": "Stillstand je Tag in der Kapazitätsplanung; leer = ganztägig.",
    }

    class Meta:
        model = Wartungsplan
        fields = ["code", "bezeichnung", "arbeitsplatz", "anlage", "werkzeug", "beschreibung", "taetigkeiten", "intervall_wert",
                  "intervall_einheit", "zaehler", "intervall_zaehler", "beginn", "letzte_ausfuehrung",
                  "letzter_zaehlerstand", "vorlauf_tage", "vorlauf_zaehler", "dauer_tage", "dauer_stunden",
                  "automatisch_einplanen", "verantwortlich", "aktiv"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2}), "taetigkeiten": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._objekt_felder()
        self.fields["zaehler"].queryset = Zaehler.objects.filter(aktiv=True)
        self.fields["verantwortlich"].queryset = _benutzer()

    def clean(self):
        daten = super().clean()
        self._objekt_pruefen(daten)
        zeit = daten.get("intervall_wert")
        zaehler, zint = daten.get("zaehler"), daten.get("intervall_zaehler")
        if bool(zaehler) != bool(zint):
            raise forms.ValidationError("Für die zählerbasierte Wartung Zähler und Zählerintervall angeben.")
        if not zeit and not zint:
            raise forms.ValidationError("Bitte ein Zeitintervall und/oder ein Zählerintervall angeben.")
        if zint is not None and zint <= 0:
            self.add_error("intervall_zaehler", "Das Zählerintervall muss größer als 0 sein.")
        if daten.get("dauer_stunden") is not None and not (0 < daten["dauer_stunden"] <= 24):
            self.add_error("dauer_stunden", "Zwischen 0 und 24 Stunden (leer = ganztägig).")
        return daten


class PlanTeilForm(ErpModelForm):
    class Meta:
        model = WartungsplanTeil
        fields = ["artikel", "menge"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).select_related("einheit")


class AuftragForm(_ObjektMixin, ErpForm):
    titel = forms.CharField(label="Titel", max_length=200)
    art = forms.ChoiceField(label="Art", choices=[(Wartungsauftrag.Art.SONSTIG, "Sonstige Instandsetzung"),
                                                  (Wartungsauftrag.Art.STOERUNG, "Störungsbeseitigung")])
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", queryset=Arbeitsplatz.objects.none(), required=False)
    anlage = forms.ModelChoiceField(label="Anlage", queryset=Anlage.objects.none(), required=False)
    werkzeug = forms.ModelChoiceField(label="Werkzeug / Vorrichtung", queryset=Werkzeug.objects.none(),
                                      required=False)
    prioritaet = forms.ChoiceField(label="Priorität", choices=Prioritaet.choices, initial=Prioritaet.MITTEL)
    faellig_am = forms.DateField(label="Fällig am", initial=timezone.localdate, required=False)
    zustaendig = forms.ModelChoiceField(label="Zuständig", queryset=_benutzer(), required=False)
    beschreibung = forms.CharField(label="Beschreibung", widget=forms.Textarea(attrs={"rows": 3}), required=False)
    checkliste = forms.CharField(label="Checkliste (eine Tätigkeit je Zeile)", required=False,
                                 widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._objekt_felder()
        self.fields["zustaendig"].queryset = _benutzer()

    def clean(self):
        daten = super().clean()
        self._objekt_pruefen(daten)
        return daten


class EinplanenForm(ErpForm):
    geplant_von = forms.DateField(label="Von")
    geplant_bis = forms.DateField(label="Bis", required=False, help_text="Leer = nur ein Tag.")
    stunden_je_tag = forms.DecimalField(label="Stillstand je Tag (h)", max_digits=4, decimal_places=2,
                                        required=False, help_text="Leer = ganztägig nicht verfügbar.")


class EntnahmeForm(ErpForm):
    rueckgabe = forms.BooleanField(label="Rückgabe ans Lager (statt Entnahme)", required=False)
    artikel = forms.ModelChoiceField(label="Ersatzteil", queryset=Artikel.objects.none())
    menge = forms.DecimalField(label="Menge", max_digits=12, decimal_places=3, min_value=0.001)
    lagerort = forms.ModelChoiceField(label="Lagerort", queryset=Lagerort.objects.filter(aktiv=True))
    lagerplatz = forms.ModelChoiceField(label="Lagerplatz", required=False,
                                        queryset=Lagerplatz.objects.filter(aktiv=True).select_related("lagerort"))
    chargennummer = forms.CharField(label="Charge / Seriennummer", max_length=50, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).select_related("einheit")

    def clean(self):
        daten = super().clean()
        ort, platz = daten.get("lagerort"), daten.get("lagerplatz")
        if ort and platz and platz.lagerort_id != ort.pk:
            self.add_error("lagerplatz", f"Der Platz gehört nicht zu Lagerort {ort.code}.")
        artikel = daten.get("artikel")
        if artikel and (artikel.chargenpflicht or artikel.seriennummernpflicht) and not daten.get("chargennummer"):
            self.add_error("chargennummer", "Artikel ist chargen- bzw. seriennummernpflichtig.")
        return daten


class ErledigenForm(ErpForm):
    erledigt_am = forms.DateField(label="Erledigt am", initial=timezone.localdate)
    ausgefuehrt_von = forms.CharField(label="Ausgeführt von (Name/Firma)", max_length=120, required=False)
    arbeitszeit_stunden = forms.DecimalField(label="Arbeitszeit (h)", max_digits=8, decimal_places=2,
                                             required=False, min_value=0)
    zaehlerstand = forms.DecimalField(label="Zählerstand bei Erledigung", max_digits=14, decimal_places=2,
                                      required=False, min_value=0,
                                      help_text="Leer = aktueller Zählerstand des Plans.")
    ergebnis = forms.CharField(label="Ergebnis / Befund", widget=forms.Textarea(attrs={"rows": 3}), max_length=4000)


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)
