from datetime import timedelta

from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.hallenmonitor.models import Produktionslinie
from apps.produktion.models import Fertigungsauftrag, Rueckmeldung
from apps.stammdaten.models import Arbeitsplatz, Artikel

from . import services
from .models import AusschussFehler, Befund, Fehlerart

DATUM = {"widget": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class FilterForm(ErpForm):
    """Filter der Analyse und der Rückmeldungsliste (GET). Standard: die letzten ``STANDARD_TAGE`` Tage."""

    von = forms.DateField(label="Von", required=False, **DATUM)
    bis = forms.DateField(label="Bis", required=False, **DATUM)
    linie = forms.ModelChoiceField(Produktionslinie.objects.filter(aktiv=True).order_by("code"), required=False,
                                   label="Linie", empty_label="Alle")
    arbeitsplatz = forms.ModelChoiceField(Arbeitsplatz.objects.order_by("code"), required=False,
                                          label="Arbeitsplatz", empty_label="Alle")
    artikel = forms.CharField(label="Artikelnummer", required=False, max_length=60)
    auftrag = forms.CharField(label="Fertigungsauftrag", required=False, max_length=30)
    grund = forms.ChoiceField(label="Ausschussgrund", required=False,
                              choices=[("", "Alle"), *Rueckmeldung.Grund.choices])
    fehlerart = forms.ModelChoiceField(Fehlerart.objects.all(), required=False, label="Fehlerart",
                                       empty_label="Alle")

    def clean_artikel(self):
        nummer = self.cleaned_data.get("artikel", "").strip()
        if not nummer:
            return None
        artikel = Artikel.objects.filter(artikelnummer__iexact=nummer).only("pk").first()
        if artikel is None:
            raise forms.ValidationError(f"Artikel „{nummer}“ nicht gefunden.")
        return artikel.pk

    def clean_auftrag(self):
        nummer = self.cleaned_data.get("auftrag", "").strip()
        if not nummer:
            return None
        fa = Fertigungsauftrag.objects.filter(nummer__iexact=nummer).only("pk").first()
        if fa is None:
            raise forms.ValidationError(f"Fertigungsauftrag „{nummer}“ nicht gefunden.")
        return fa.pk

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „Von“ liegen.")
        elif von and bis and (bis - von).days >= services.einstellung("MAX_ZEITRAUM_TAGE"):
            self.add_error("bis", f"Der Zeitraum darf höchstens {services.einstellung('MAX_ZEITRAUM_TAGE')} Tage "
                                  "umfassen.")
        return daten

    def analyse_filter(self, heute=None):
        """→ ``AnalyseFilter`` aus den gültigen Eingaben (ungültige Eingaben: Standardzeitraum ohne Filter)."""
        heute = heute or timezone.localdate()
        if not self.is_valid():
            return services.AnalyseFilter.standard(heute)
        d = self.cleaned_data
        bis = d.get("bis") or heute
        von = d.get("von") or bis - timedelta(days=services.einstellung("STANDARD_TAGE") - 1)
        return services.AnalyseFilter(
            von=von, bis=bis, linie=d["linie"].pk if d.get("linie") else None,
            arbeitsplatz=d["arbeitsplatz"].pk if d.get("arbeitsplatz") else None, artikel=d.get("artikel"),
            auftrag=d.get("auftrag"), grund=d.get("grund") or "",
            fehlerart=d["fehlerart"].pk if d.get("fehlerart") else None)


class AnalyseForm(FilterForm):
    gruppierung = forms.ChoiceField(label="Gruppierung", choices=list(services.GRUPPIERUNGEN.items()),
                                    required=False)
    bezug = forms.ChoiceField(label="Pareto nach", choices=list(services.BEZUEGE.items()), required=False)


class RueckmeldungFilterForm(FilterForm):
    ohne_befund = forms.BooleanField(label="Nur ohne Befund", required=False)


class BefundForm(ErpModelForm):
    """Befund zu einer Rückmeldung. Fehlerarten werden auf den Grund der Rückmeldung eingeschränkt."""

    class Meta:
        model = Befund
        fields = ["fehlerart", "ursache", "massnahme", "achtd", "abweichung"]
        widgets = {"ursache": forms.Textarea(attrs={"rows": 3}), "massnahme": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, rueckmeldung, **kwargs):
        super().__init__(*args, **kwargs)
        self.rueckmeldung = rueckmeldung
        qs = Fehlerart.objects.all()
        if rueckmeldung.ausschuss_menge > 0:
            qs = qs.filter(grund=rueckmeldung.ausschuss_grund)
        aktuell = self.instance.fehlerart_id if self.instance.pk else None
        self.fields["fehlerart"].queryset = qs.filter(aktiv=True) | qs.filter(pk=aktuell) if aktuell else \
            qs.filter(aktiv=True)
        from apps.pruefmittel.models import AchtDReport
        from apps.qualitaet.models import Abweichung
        self.fields["achtd"].queryset = AchtDReport.objects.order_by("-eroeffnet_am", "-pk")
        self.fields["achtd"].help_text = "Bestehenden 8D-Report verknüpfen (neuer interner 8D-Report: Aktion im Befund)."
        self.fields["abweichung"].queryset = Abweichung.objects.select_related("lieferant").order_by("-pk")
        self.fields["abweichung"].help_text = "Bei Materialfehlern: Lieferantenreklamation aus dem Qualitätsmodul."
        self.fields["ursache"].help_text = Befund._meta.get_field("ursache").help_text
        self.fields["massnahme"].help_text = Befund._meta.get_field("massnahme").help_text

    def speichern(self, benutzer):
        daten = {f: self.cleaned_data.get(f) for f in self.Meta.fields}
        try:
            if self.instance.pk:
                return services.befund_aendern(self.instance, benutzer, **daten)
            return services.befund_anlegen(self.rueckmeldung, benutzer, **daten)
        except AusschussFehler as exc:
            self.add_error(None, str(exc))
            return None


class WiedereroeffnenForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=500)
