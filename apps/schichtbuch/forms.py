from django import forms
from django.db.models import Q

from apps.core.forms import ErpForm, ErpModelForm
from apps.hallenmonitor.models import Produktionslinie
from apps.instandhaltung.models import Stoermeldung, Wartungsauftrag
from apps.produktion.models import Fertigungsauftrag

from . import services
from .models import Eintrag, EintragVersion, Kategorie, Schicht, Uebergabe


def _zustaendig_feld(**kwargs):
    return forms.ModelChoiceField(services.zustaendige_auswahl(), required=False, label="Zuständig",
                                  empty_label="– niemand –", **kwargs)


def _mit_aktuellem(qs, user_id):
    if not user_id:
        return qs
    return qs.model.objects.filter(Q(pk__in=qs.values("pk")) | Q(pk=user_id)).order_by(*qs.query.order_by)


def _personen_label(user):
    return user.get_full_name() or user.get_username()


class EintragForm(ErpModelForm):
    """Inhalt einer Version (Entwurf). Zuständigkeit nur bei der Ersterfassung; danach über „Bearbeiten“."""

    verantwortlich = _zustaendig_feld(help_text="Wer kümmert sich um den Punkt? Änderungen nach der Freigabe "
                                                "werden protokolliert.")
    feldhilfen = {
        "linie": "Leer lassen, wenn der Punkt die ganze Schicht betrifft (für alle sichtbar).",
        "arbeitsplatz": "Optional; ein Arbeitsplatz einer Linie macht den Punkt für diese Linie sichtbar.",
        "fertigungsauftrag": "Nur offene Fertigungsaufträge (freigegeben, in Arbeit, teilgefertigt).",
        "wartungsauftrag": "Nur nicht abgeschlossene Wartungsaufträge.",
        "stoermeldung": "Nur offene Störmeldungen.",
        "korrekturgrund": "Pflicht bei Korrekturen – warum wird der freigegebene Eintrag geändert?",
    }

    class Meta:
        model = EintragVersion
        fields = services.INHALTSFELDER + ["korrekturgrund"]
        widgets = {"text": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, korrektur=False, mit_zustaendig=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["schicht"].queryset = Schicht.objects.filter(aktiv=True)
        self.fields["linie"].queryset = Produktionslinie.objects.filter(aktiv=True).order_by("code")
        self.fields["fertigungsauftrag"].queryset = Fertigungsauftrag.objects.filter(
            status__in=Fertigungsauftrag.OFFENE_STATI).select_related("artikel").order_by("-pk")
        self.fields["wartungsauftrag"].queryset = Wartungsauftrag.objects.exclude(
            status__in=[Wartungsauftrag.Status.ERLEDIGT, Wartungsauftrag.Status.STORNIERT]).order_by("-pk")
        self.fields["stoermeldung"].queryset = Stoermeldung.objects.filter(
            status__in=[Stoermeldung.Status.NEU, Stoermeldung.Status.IN_ARBEIT]).order_by("-pk")
        # bei Korrekturen die bereits verknüpften (evtl. inzwischen abgeschlossenen) Vorgänge zulassen
        inst = self.instance
        for feld, modell in (("fertigungsauftrag", Fertigungsauftrag), ("wartungsauftrag", Wartungsauftrag),
                             ("stoermeldung", Stoermeldung)):
            wert = getattr(inst, f"{feld}_id", None) if inst.pk else None
            if wert:
                self.fields[feld].queryset = (self.fields[feld].queryset | modell.objects.filter(pk=wert)).distinct()
        self.fields["verantwortlich"].label_from_instance = _personen_label
        if korrektur:
            self.fields["korrekturgrund"].required = True
        else:
            del self.fields["korrekturgrund"]
        if not mit_zustaendig:
            del self.fields["verantwortlich"]
        elif inst.pk:
            self.fields["verantwortlich"].queryset = _mit_aktuellem(self.fields["verantwortlich"].queryset,
                                                                    inst.eintrag.verantwortlich_id)

    def daten(self):
        return dict(self.cleaned_data)


class BearbeitenForm(ErpForm):
    status = forms.ChoiceField(label="Bearbeitungsstatus", choices=Eintrag.Status.choices)
    verantwortlich = _zustaendig_feld()
    kommentar = forms.CharField(label="Kommentar", required=False, max_length=2000,
                                widget=forms.Textarea(attrs={"rows": 2}),
                                help_text="Wird im Verlauf protokolliert und ist für die Folgeschicht sichtbar.")

    def __init__(self, *args, aktuell=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["verantwortlich"].label_from_instance = _personen_label
        if aktuell is not None:
            # bisher Zuständige bleiben auswählbar, auch wenn ihnen das Leserecht inzwischen fehlt
            self.fields["verantwortlich"].queryset = _mit_aktuellem(self.fields["verantwortlich"].queryset, aktuell)


class KorrekturForm(ErpForm):
    korrekturgrund = forms.CharField(label="Korrekturgrund", max_length=300,
                                     help_text="Warum wird der freigegebene Eintrag korrigiert?")


class UebergabeNeuForm(ErpModelForm):
    class Meta:
        model = Uebergabe
        fields = ["datum", "schicht", "linie", "bemerkung"]
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, linien=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["schicht"].queryset = Schicht.objects.filter(aktiv=True)
        qs = Produktionslinie.objects.filter(aktiv=True).order_by("code")
        if linien is not None:
            qs = qs.filter(pk__in=linien)
        self.fields["linie"].queryset = qs
        self.fields["linie"].empty_label = "– alle Linien –"


class FilterForm(ErpForm):
    """Filter der Übersicht (GET)."""

    STATUS = [("offen", "Offen und in Bearbeitung"), ("", "Alle"), *Eintrag.Status.choices]

    status = forms.ChoiceField(label="Status", choices=STATUS, required=False)
    kategorie = forms.ChoiceField(label="Kategorie", choices=[("", "Alle"), *Kategorie.choices], required=False)
    linie = forms.ModelChoiceField(Produktionslinie.objects.filter(aktiv=True).order_by("code"), required=False,
                                   label="Linie", empty_label="Alle")
    schicht = forms.ModelChoiceField(Schicht.objects.all(), required=False, label="Schicht", empty_label="Alle")
    von = forms.DateField(label="Von", required=False)
    bis = forms.DateField(label="Bis", required=False)
    q = forms.CharField(label="Suche", required=False, max_length=100)
    mir = forms.BooleanField(label="Mir zugewiesen", required=False)

