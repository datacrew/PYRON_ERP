from django import forms

from apps.core.forms import ErpForm
from apps.lager.models import Lagerort, Lagerplatz
from apps.produktion.models import Fertigungsauftrag

from . import services
from .models import Bereitstellliste, Bereitstellort


class FilterForm(ErpForm):
    STATUS = [("aktiv", "Aktiv (offen bis bereitgestellt)"), ("", "Alle")] + list(Bereitstellliste.Status.choices)

    status = forms.ChoiceField(choices=STATUS, required=False, label="Status")
    bereitstellort = forms.ModelChoiceField(Bereitstellort.objects.all(), required=False, label="Bereitstellort",
                                            empty_label="– alle –")
    bis = forms.DateField(required=False, label="Bedarf bis")
    q = forms.CharField(required=False, label="Suche", widget=forms.TextInput(attrs={"placeholder": "Liste, FA, Artikel"}))
    ueberfaellig = forms.BooleanField(required=False, label="nur überfällige")


class ListeNeuForm(ErpForm):
    fertigungsauftrag = forms.ModelChoiceField(
        Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).select_related("artikel")
        .order_by("nummer"), label="Fertigungsauftrag",
        help_text="Nur freigegebene, offene Aufträge (Material wird bei der Freigabe aus der Stückliste übernommen).")
    bereitstellort = forms.ModelChoiceField(Bereitstellort.objects.filter(aktiv=True), required=False,
                                            label="Bereitstellort", empty_label="– Vorschlag –",
                                            help_text="Leer = Vorschlag über Arbeitsplatz/Linie des ersten "
                                                      "Arbeitsgangs bzw. Standard-Bereitstellort.")
    bedarfstermin = forms.DateField(required=False, label="Bedarfstermin",
                                    help_text="Leer = geplanter Start bzw. Starttermin des Auftrags.")
    bemerkung = forms.CharField(required=False, max_length=300, label="Bemerkung")


class KommissionierForm(ErpForm):
    menge = forms.DecimalField(max_digits=14, decimal_places=3, min_value=0.001, label="Menge")
    bestand = forms.ModelChoiceField(None, required=False, label="Quellbestand", empty_label="– wählen –",
                                     help_text="FEFO-Reihenfolge; gesperrte Chargen und Bereitstellorte sind "
                                               "ausgeschlossen.")
    charge_scan = forms.CharField(required=False, label="oder Charge scannen",
                                  widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "off"}),
                                  help_text="Chargen-/Seriennummer per Barcodescanner – wählt den Quellbestand.")

    def __init__(self, *args, position, **kwargs):
        super().__init__(*args, **kwargs)
        self.position = position
        self.fields["bestand"].queryset = services.quell_bestaende(position)
        self.fields["bestand"].label_from_instance = lambda b: (
            f"{b.lagerplatz or b.lagerort.code}"
            + (f" · Charge {b.charge.chargennummer}" if b.charge_id else "")
            + (f" · MHD {b.charge.mhd:%d.%m.%Y}" if b.charge_id and b.charge.mhd else "")
            + (" (abgelaufen)" if b.charge_id and b.charge.abgelaufen else "")
            + f" · {b.menge.normalize():f} {position.artikel.einheit.code}")

    def clean(self):
        daten = super().clean()
        if self.errors:
            return daten
        if daten.get("charge_scan"):
            try:
                daten["bestand"] = services.bestand_per_charge(self.position, daten["charge_scan"])
            except services.BereitstellungFehler as exc:
                raise forms.ValidationError(str(exc)) from exc
            daten["gescannt"] = True
        elif not daten.get("bestand"):
            raise forms.ValidationError("Bitte einen Quellbestand wählen oder eine Charge scannen.")
        return daten


def _charge_feld(position):
    wahl = [(str(c.pk) if c else "", f"{c.chargennummer if c else 'ohne Charge'} · {m.normalize():f} "
             f"{position.artikel.einheit.code}") for c, m in services.chargen_an_linie(position)]
    return forms.ChoiceField(choices=wahl, label="Charge am Bereitstellort", required=False)


class _AnLinieForm(ErpForm):
    def __init__(self, *args, position, **kwargs):
        super().__init__(*args, **kwargs)
        self.position = position
        self.fields["charge"] = _charge_feld(position)
        self.order_fields(["charge"])

    def charge(self):
        pk = self.cleaned_data.get("charge")
        if not pk:
            return None
        from apps.lager.models import Charge

        return Charge.objects.get(pk=pk, artikel=self.position.artikel)


class VerbrauchForm(_AnLinieForm):
    menge = forms.DecimalField(max_digits=14, decimal_places=3, min_value=0.001, label="Menge")


class RuecklagerForm(_AnLinieForm):
    menge = forms.DecimalField(max_digits=14, decimal_places=3, min_value=0.001, label="Menge")
    lagerort = forms.ModelChoiceField(Lagerort.objects.none(), label="Nach Lagerort")
    lagerplatz = forms.ModelChoiceField(Lagerplatz.objects.select_related("lagerort"), required=False,
                                        label="Nach Lagerplatz")
    grund = forms.CharField(required=False, max_length=200, label="Grund")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lagerort"].queryset = Lagerort.objects.filter(aktiv=True).exclude(
            pk__in=services.bereitstell_lagerort_ids())

    def clean(self):
        daten = super().clean()
        ort, platz = daten.get("lagerort"), daten.get("lagerplatz")
        if ort and platz and platz.lagerort_id != ort.pk:
            self.add_error("lagerplatz", "Der Lagerplatz gehört nicht zum gewählten Lagerort.")
        return daten


class StornoForm(ErpForm):
    grund = forms.CharField(max_length=300, label="Stornogrund")


class ScanForm(ErpForm):
    code = forms.CharField(max_length=60, label="Barcode",
                           widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "off",
                                                         "placeholder": "BSP-… oder Listennummer"}))
