from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Geschaeftspartner

from .models import BUDGETFELDER, Kostenart, Meilenstein, Projekt, Projektphase, Projektzuordnung


def _benutzer():
    return get_user_model().objects.filter(is_active=True).order_by("username")


class ProjektForm(ErpModelForm):
    feldhilfen = {
        "auftrag": "Optional: Auftragswert und die Fertigungsaufträge der Positionen fließen automatisch ein.",
        "kostenstelle": "Für Auswertungen je Kostenstelle, z. B. „KONSTR“.",
        "start": "Beginn der Projektlaufzeit – Phasen und Meilensteine müssen in der Laufzeit liegen.",
        "budget_material": "Netto. Ist = Rechnungen zu zugeordneten Bestellungen, Materialentnahmen der FAs.",
        "budget_fremdleistung": "Netto, z. B. Dienstleister, Montagefirmen, Gutachten.",
        "budget_personal": "Netto. Ist = Stempelzeiten der FAs und gebuchte Projektstunden.",
        "budget_sonstiges": "Netto, z. B. Reisekosten, Gebühren.",
        "stundensatz": "Für manuell gebuchte Projektstunden; leer = Standard aus ERP_PROJEKTE_STUNDENSATZ.",
    }

    class Meta:
        model = Projekt
        fields = ["titel", "kunde", "auftrag", "kostenstelle", "verantwortlich", "start", "ende", "budget_material",
                  "budget_fremdleistung", "budget_personal", "budget_sonstiges", "stundensatz", "beschreibung"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, budget_gesperrt=False, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.vertrieb.models import Auftrag

        f = self.fields
        f["kunde"].queryset = Geschaeftspartner.objects.filter(ist_kunde=True).order_by("name")
        auftraege = Auftrag.objects.exclude(status="STORNIERT").filter(
            Q(projekte__isnull=True) | Q(pk=self.instance.auftrag_id or 0)).select_related("partner")
        f["auftrag"].queryset = auftraege.order_by("-bestelldatum", "-pk")
        f["auftrag"].label_from_instance = lambda a: f"{a.nummer} – {a.partner.name}"
        f["verantwortlich"].queryset = _benutzer()
        if not self.instance.pk:
            f["start"].initial = timezone.localdate()
        if budget_gesperrt:
            for name in ("budget_material", "budget_fremdleistung", "budget_personal", "budget_sonstiges"):
                f[name].disabled = True
                f[name].help_text = "Gesperrt: Nach dem Projektstart ändert nur, wer das Freigaberecht hat."
        for name in BUDGETFELDER.values():
            f[name].required = False

    def clean(self):
        daten = super().clean()
        for name in BUDGETFELDER.values():
            if name in daten and daten[name] is None:
                daten[name] = Decimal("0")             # leeres Budgetfeld = 0 €
        return daten


class PhaseForm(ErpModelForm):
    feldhilfen = {
        "vorgaenger": "Ende-Anfang-Beziehung: die Phase beginnt frühestens am Ende des Vorgängers.",
        "fortschritt": "0–100 %. Der Projektfortschritt ist der nach Dauer gewichtete Mittelwert der Phasen.",
        "budget": "Optionaler Planwert zur Aufteilung des Projektbudgets (informativ).",
        "reihenfolge": "Sortierung im Gantt-Diagramm.",
    }

    class Meta:
        model = Projektphase
        fields = ["name", "start", "ende", "fortschritt", "vorgaenger", "verantwortlich", "budget", "reihenfolge",
                  "beschreibung"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, projekt=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = projekt.phasen.all()
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        self.fields["vorgaenger"].queryset = qs
        self.fields["verantwortlich"].queryset = _benutzer()
        self.fields["reihenfolge"].required = False
        self.fields["budget"].required = False
        self.fields["fortschritt"].widget.attrs.update({"min": 0, "max": 100})
        if not self.instance.pk:
            letzte = qs.order_by("-ende").first()
            self.fields["start"].initial = letzte.ende if letzte else projekt.start
            self.fields["ende"].initial = projekt.ende

    def clean_reihenfolge(self):
        return self.cleaned_data.get("reihenfolge") or 10

    def clean_budget(self):
        return self.cleaned_data.get("budget") or Decimal("0")


class MeilensteinForm(ErpModelForm):
    feldhilfen = {"beschreibung": "z. B. Abnahmekriterium oder Lieferumfang.",
                  "phase": "Optional – der Meilenstein erscheint dann in der Zeile der Phase."}

    class Meta:
        model = Meilenstein
        fields = ["name", "termin", "phase", "beschreibung"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, projekt=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phase"].queryset = projekt.phasen.all()


class ZuordnungForm(ErpForm):
    feldhilfen = {"nummer": "Nummer der Bestellung, interne Nummer der Eingangsrechnung bzw. FA-Nummer.",
                  "kostenart": "Bei Fertigungsaufträgen automatisch: Material bzw. Personal (Zeiten)."}

    art = forms.ChoiceField(label="Art", choices=Projektzuordnung.Art.choices)
    nummer = forms.CharField(label="Belegnummer", max_length=40)
    kostenart = forms.ChoiceField(label="Kostenart", choices=[("", "Standard je Art")] + list(Kostenart.choices),
                                  required=False)
    phase = forms.ModelChoiceField(label="Phase", queryset=Projektphase.objects.none(), required=False)

    def __init__(self, *args, projekt=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phase"].queryset = projekt.phasen.all()
        self.fields["nummer"].widget.attrs["list"] = "belegvorschlaege"

    def clean(self):
        from apps.einkauf.models import Bestellung
        from apps.fibu.models import Eingangsrechnung
        from apps.produktion.models import Fertigungsauftrag

        daten = super().clean()
        art, nummer = daten.get("art"), (daten.get("nummer") or "").strip()
        if not art or not nummer:
            return daten
        A = Projektzuordnung.Art
        if art == A.BESTELLUNG:
            beleg = Bestellung.objects.filter(nummer=nummer).first()
        elif art == A.EINGANGSRECHNUNG:
            beleg = Eingangsrechnung.objects.filter(nummer=nummer).first()
        else:
            beleg = Fertigungsauftrag.objects.filter(nummer=nummer).first()
        if beleg is None:
            self.add_error("nummer", f"Keine {A(art).label} mit der Nummer „{nummer}“ gefunden.")
        daten["beleg"] = beleg
        return daten


class BuchungForm(ErpForm):
    feldhilfen = {"stunden": "Optional: ohne Betrag wird Stunden × Stundensatz des Projekts gebucht.",
                  "betrag": "Netto; leer bei Stundenbuchung. Gebuchte Werte sind unveränderlich "
                            "(Korrektur per Storno).",
                  "datum": "Leistungs- bzw. Belegdatum, nicht in der Zukunft."}

    datum = forms.DateField(label="Datum")
    kostenart = forms.ChoiceField(label="Kostenart", choices=[("", "– bitte wählen –")] + list(Kostenart.choices),
                                  required=False)
    text = forms.CharField(label="Buchungstext", max_length=200)
    stunden = forms.DecimalField(label="Stunden", max_digits=8, decimal_places=2, required=False, min_value=0)
    betrag = forms.DecimalField(label="Betrag netto", max_digits=14, decimal_places=2, required=False)
    phase = forms.ModelChoiceField(label="Phase", queryset=Projektphase.objects.none(), required=False)

    def __init__(self, *args, projekt=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phase"].queryset = projekt.phasen.all()
        self.fields["datum"].initial = timezone.localdate()


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=250, required=False)


class VerschiebenForm(ErpForm):
    tage = forms.IntegerField(label="Tage", min_value=-3650, max_value=3650)
