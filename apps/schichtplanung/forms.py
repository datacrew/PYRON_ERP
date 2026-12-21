from datetime import timedelta

from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.hallenmonitor.models import Produktionslinie
from apps.schichtbuch.models import Schicht
from apps.stammdaten.models import Arbeitsplatz, Mitarbeiter

from .models import ABWESENHEITSFELDER, PLANFELDER, Abwesenheit, Plan


def _aktive_mitarbeiter():
    return Mitarbeiter.objects.filter(aktiv=True).order_by("nachname", "vorname", "personalnummer")


class PlanForm(ErpModelForm):
    feldhilfen = {"von": "Erster Tag des Plans (höchstens 62 Tage je Plan).",
                  "bemerkung": "Interne Bemerkung, z. B. Anlass einer neuen Version."}

    class Meta:
        model = Plan
        fields = PLANFELDER
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["linie"].queryset = Produktionslinie.objects.filter(aktiv=True)
        if self.instance.vorgaenger_id:
            for f in ("linie", "von", "bis"):
                self.fields[f].disabled = True

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „von“ liegen.")
        return daten


class EinsatzForm(ErpForm):
    von = forms.DateField(label="Von")
    bis = forms.DateField(label="Bis", required=False, help_text="Leer = nur ein Tag.")
    schicht = forms.ModelChoiceField(label="Schicht", queryset=Schicht.objects.filter(aktiv=True))
    mitarbeiter = forms.ModelMultipleChoiceField(label="Mitarbeiter", queryset=None,
                                                 widget=forms.SelectMultiple(attrs={"size": 6}),
                                                 help_text="Mehrfachauswahl mit Strg bzw. Umschalt.")
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", required=False, queryset=None,
                                          help_text="Optional – mit Arbeitsplatz wird die Pflichtqualifikation geprüft.")
    wochenende = forms.BooleanField(label="Samstag und Sonntag auslassen", required=False, initial=True)
    bemerkung = forms.CharField(label="Bemerkung", required=False, max_length=200)

    def __init__(self, *args, plan=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = plan
        self.fields["mitarbeiter"].queryset = _aktive_mitarbeiter()
        aps = plan.linie.arbeitsplaetze.filter(aktiv=True) if plan else Arbeitsplatz.objects.none()
        self.fields["arbeitsplatz"].queryset = aps.order_by("code") if aps.exists() else \
            Arbeitsplatz.objects.filter(aktiv=True).order_by("code")
        if plan and not self.is_bound:
            self.initial.setdefault("von", plan.von)

    def tage(self):
        d = self.cleaned_data
        von, bis = d["von"], d.get("bis") or d["von"]
        tage, tag = [], von
        while tag <= bis:
            if not (d.get("wochenende") and tag.weekday() >= 5 and bis != von):
                tage.append(tag)
            tag += timedelta(days=1)
        return tage

    def clean(self):
        d = super().clean()
        von, bis = d.get("von"), d.get("bis") or d.get("von")
        if von and bis:
            if bis < von:
                self.add_error("bis", "„Bis“ darf nicht vor „von“ liegen.")
            elif self.plan and (von < self.plan.von or bis > self.plan.bis):
                self.add_error("von", f"Bitte nur Tage im Planzeitraum "
                                      f"({self.plan.von:%d.%m.%Y}–{self.plan.bis:%d.%m.%Y}).")
        return d


class FreigabeForm(ErpForm):
    bestaetigt = forms.BooleanField(label="Die Warnungen wurden geprüft und sind bekannt bzw. geregelt.",
                                    required=False)
    begruendung = forms.CharField(label="Bemerkung zur Freigabe", required=False, max_length=300)


class AbwesenheitForm(ErpModelForm):
    genehmigen = forms.BooleanField(label="Gleich genehmigen", required=False,
                                    help_text="Nur mit Freigaberecht, z. B. für nachträglich gemeldete "
                                              "Arbeitsunfähigkeit.")

    class Meta:
        model = Abwesenheit
        fields = ABWESENHEITSFELDER

    def __init__(self, *args, darf_genehmigen=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mitarbeiter"].queryset = _aktive_mitarbeiter()
        if not darf_genehmigen or self.instance.pk:
            del self.fields["genehmigen"]
        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("von", timezone.localdate())

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis") and d["bis"] < d["von"]:
            self.add_error("bis", "„Bis“ darf nicht vor „von“ liegen.")
        return d


class EntscheidungForm(ErpForm):
    begruendung = forms.CharField(label="Begründung", required=False, max_length=300)
    bestaetigt = forms.BooleanField(label="Warnungen geprüft", required=False)


class TauschForm(ErpForm):
    uebernehmer = forms.ModelChoiceField(label="Übernimmt die Schicht", queryset=None)
    begruendung = forms.CharField(label="Begründung", required=False, max_length=300)

    def __init__(self, *args, einsatz=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = _aktive_mitarbeiter()
        if einsatz is not None:
            qs = qs.exclude(pk=einsatz.mitarbeiter_id)
        self.fields["uebernehmer"].queryset = qs


class PlanFilterForm(ErpForm):
    linie = forms.ModelChoiceField(label="Linie", required=False, queryset=Produktionslinie.objects.filter(aktiv=True))
    status = forms.ChoiceField(label="Status", required=False, choices=[("", "alle")] + list(Plan.Status.choices))
