from types import SimpleNamespace

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.einkauf.models import Bestellung
from apps.fibu.models import Eingangsrechnung
from apps.stammdaten.models import Geschaeftspartner

from .models import Anlage, Anlagenklasse, Investition, Methode

FELDHILFEN = {
    "klasse": "Bestimmt Bestands-/AfA-Konto, Standard-Methode und Nutzungsdauer (amtliche AfA-Tabelle).",
    "anschaffungsdatum": "Lieferung/Betriebsbereitschaft – ab diesem Monat wird abgeschrieben (Monat zählt voll).",
    "anschaffungskosten": "Netto inkl. Anschaffungsnebenkosten, abzüglich Skonto/Rabatt.",
    "eingangsrechnung": "Optional: Lieferant, Bestellung, Datum und Nettobetrag werden übernommen, wenn leer. "
                        "Die Rechnungspositionen auf das Bestandskonto buchen.",
    "investition": "Verknüpft die Anlage mit dem Investitionsplan (Ist-Wert). Nur genehmigte/bestellte Positionen.",
    "kostenstelle": "Für Kostenrechnung und Investitionsbudget, z. B. „FERT“.",
    "methode": "Leer = automatisch: bis zur GWG-Grenze Sofortabschreibung, sonst Methode der Anlagenklasse.",
    "nutzungsdauer_monate": "Leer bzw. 0 = Vorgabe der Anlagenklasse, z. B. 36 = 3 Jahre.",
    "degressiv_satz": "Leer = steuerlicher Höchstsatz (z. B. 3-fach linear, max. 30 % für Anschaffungen "
                      "07/2025–12/2027).",
    "uebernahme_bis": "Nur bei Übernahme aus einem Altsystem: Monat, bis zu dem die AfA dort gebucht wurde.",
    "afa_uebernahme": "Kumulierte AfA aus dem Altsystem bis zum oben genannten Monat.",
    "inventarnummer": "Wird automatisch vergeben (Nummernkreis ANLAGE).",
}

ERWEITERT = ("methode", "nutzungsdauer_monate", "degressiv_satz", "uebernahme_bis", "afa_uebernahme", "bestellung",
             "lieferant", "seriennummer", "bemerkung")


class _TeilMixin:
    """Formular in Basis- und eingeklappte erweiterte Felder aufteilen (für generic/_formfelder.html)."""

    erweitert = ERWEITERT

    def _teil(self, namen, fehler=True):
        return SimpleNamespace(visible_fields=[self[n] for n in self.fields if n in namen],
                               hidden_fields=[], non_field_errors=self.non_field_errors() if fehler else None)

    def basis(self):
        return self._teil([n for n in self.fields if n not in self.erweitert])

    def erweiterte(self):
        return self._teil(self.erweitert, fehler=False)

    def erweitert_fehler(self):
        return any(self[n].errors for n in self.fields if n in self.erweitert)


class AnlageForm(_TeilMixin, ErpModelForm):
    feldhilfen = FELDHILFEN

    class Meta:
        model = Anlage
        fields = ["bezeichnung", "klasse", "anschaffungsdatum", "anschaffungskosten", "kostenstelle", "standort",
                  "eingangsrechnung", "investition", "methode", "nutzungsdauer_monate", "degressiv_satz",
                  "uebernahme_bis", "afa_uebernahme", "lieferant", "bestellung", "seriennummer", "bemerkung"]
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, gesperrt=False, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["klasse"].queryset = Anlagenklasse.objects.filter(aktiv=True)
        f["methode"].required = False
        f["methode"].choices = [("", "automatisch (aus Klasse / GWG-Grenze)")] + list(Methode.choices)
        f["nutzungsdauer_monate"].required = False
        f["afa_uebernahme"].required = False
        for feld in ("anschaffungsdatum", "anschaffungskosten"):
            f[feld].required = False  # aus Eingangsrechnung übernehmbar; Service prüft
        f["lieferant"].queryset = Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name")
        f["eingangsrechnung"].queryset = Eingangsrechnung.objects.exclude(
            status=Eingangsrechnung.Status.STORNIERT).select_related("lieferant").order_by("-rechnungsdatum")
        f["bestellung"].queryset = Bestellung.objects.select_related("lieferant").order_by("-pk")
        inv = Investition.objects.filter(status__in=(Investition.Status.GENEHMIGT, Investition.Status.BESTELLT,
                                                     Investition.Status.AKTIVIERT))
        if self.instance and self.instance.investition_id:
            inv = inv | Investition.objects.filter(pk=self.instance.investition_id)
        f["investition"].queryset = inv.order_by("-jahr", "nummer")
        if gesperrt:
            for feld in ("klasse", "anschaffungsdatum", "anschaffungskosten", "methode", "nutzungsdauer_monate",
                         "degressiv_satz", "uebernahme_bis", "afa_uebernahme"):
                f[feld].disabled = True
                f[feld].help_text = "Gesperrt: AfA bereits gebucht bzw. Anlage abgegangen."

    def clean_nutzungsdauer_monate(self):
        return self.cleaned_data.get("nutzungsdauer_monate") or 0

    def clean_afa_uebernahme(self):
        from .models import NULL
        return self.cleaned_data.get("afa_uebernahme") or NULL


class AbgangForm(ErpForm):
    feldhilfen = {"datum": "AfA wird bis einschließlich Abgangsmonat gebucht, der Restbuchwert als Anlagenabgang.",
                  "erloes": "Nur informativ – den Verkauf über eine Ausgangsrechnung (mit USt) fakturieren.",
                  "bemerkung": "Erscheint im Protokoll, z. B. Käufer oder Entsorgungsnachweis."}

    datum = forms.DateField(label="Abgangsdatum")
    abgangsart = forms.ChoiceField(label="Abgangsart", choices=Anlage.Abgangsart.choices)
    erloes = forms.DecimalField(label="Erlös netto", max_digits=14, decimal_places=2, required=False, min_value=0)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)

    def clean_datum(self):
        d = self.cleaned_data["datum"]
        if d > timezone.localdate():
            raise forms.ValidationError("Das Abgangsdatum darf nicht in der Zukunft liegen.")
        return d


class AfaLaufForm(ErpForm):
    jahr = forms.IntegerField(label="Jahr", min_value=2000, max_value=2100)
    monat = forms.TypedChoiceField(label="Monat", coerce=int, choices=[(m, f"{m:02d}") for m in range(1, 13)])


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=250, required=False)


class InvestitionForm(ErpModelForm):
    feldhilfen = {
        "planbetrag": "Geschätzte Anschaffungskosten netto – Grundlage für Budget und Plan-AfA.",
        "klasse": "Optional: ermöglicht die Vorschau der Abschreibungen (Plan-AfA) in den Folgejahren.",
        "monat": "Geplanter Anschaffungsmonat – bestimmt die Plan-AfA im ersten Jahr (leer = Juli).",
        "kostenstelle": "Budget wird je Kostenstelle ausgewertet.",
        "bestellung": "Nach der Bestellung verknüpfen; Status dann „Bestellt“.",
    }

    class Meta:
        model = Investition
        fields = ["titel", "jahr", "monat", "kostenstelle", "klasse", "planbetrag", "prioritaet", "verantwortlich",
                  "bestellung", "beschreibung"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, nur_offen=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["klasse"].queryset = Anlagenklasse.objects.filter(aktiv=True)
        self.fields["verantwortlich"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")
        self.fields["bestellung"].queryset = Bestellung.objects.select_related("lieferant").order_by("-pk")
        if not self.instance.pk:
            self.fields["jahr"].initial = timezone.localdate().year + 1
        if nur_offen:
            for n, feld in self.fields.items():
                if n not in ("bestellung", "verantwortlich", "beschreibung"):
                    feld.disabled = True
