from django import forms

from apps.core.forms import BootstrapMixin

from .models import Etikettendruck, Etikettenformat, Etikettenvorlage


class FormatForm(BootstrapMixin, forms.ModelForm):
    feldhilfen = {"rand_oben_mm": "Abstand vom oberen Seitenrand bis zur ersten Etikettenzeile (nur Bogen).",
                  "rand_links_mm": "Abstand vom linken Seitenrand bis zur ersten Etikettenspalte (nur Bogen)."}

    class Meta:
        model = Etikettenformat
        fields = ["name", "beschreibung", "art", "breite_mm", "hoehe_mm", "seite_breite_mm", "seite_hoehe_mm",
                  "spalten", "zeilen", "abstand_x_mm", "abstand_y_mm", "rand_oben_mm", "rand_links_mm", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("breite_mm", "hoehe_mm"):
            self.fields[name].widget.attrs.update({"min": 5, "max": 500, "step": "0.1"})
        self._bootstrap()

    def clean(self):
        daten = super().clean()
        for name in ("breite_mm", "hoehe_mm"):
            wert = daten.get(name)
            if wert is not None and not 5 <= wert <= 500:
                self.add_error(name, "Zulässig sind 5 bis 500 mm.")
        for name in ("spalten", "zeilen"):
            wert = daten.get(name)
            if wert is not None and not 1 <= wert <= 20:
                self.add_error(name, "Zulässig sind 1 bis 20.")
        return daten


class VorlageForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Etikettenvorlage
        fields = ["name", "beschreibung", "kontext", "format", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Etikettenformat.objects.filter(aktiv=True)
        if self.instance.pk and self.instance.format_id:
            qs = Etikettenformat.objects.filter(aktiv=True) | Etikettenformat.objects.filter(
                pk=self.instance.format_id)
        self.fields["format"].queryset = qs.order_by("-standard", "name")
        self._bootstrap()


class KopierenForm(BootstrapMixin, forms.Form):
    name = forms.CharField(label="Bezeichnung der Kopie", max_length=100, required=False,
                           help_text="Leer = „… (Kopie)“.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class DruckForm(BootstrapMixin, forms.Form):
    vorlage = forms.ModelChoiceField(Etikettenvorlage.objects.none(), label="Vorlage", empty_label=None)
    ids = forms.CharField(label="Datensätze (IDs)", required=False, max_length=4000,
                          help_text="Kommagetrennte IDs – werden über die Schaltflächen „Etikett“ vorbelegt.")
    anzahl = forms.IntegerField(label="Anzahl je Datensatz", min_value=1, max_value=1000, initial=1)
    menge = forms.CharField(label="Menge (Variable {menge})", required=False, max_length=30)
    startposition = forms.IntegerField(label="Startposition auf dem Bogen", min_value=1, max_value=400, initial=1,
                                       help_text="Bereits benutzte Etiketten eines angebrochenen Bogens "
                                                 "überspringen (1 = links oben, zeilenweise).")
    ausgabe = forms.ChoiceField(label="Ausgabe", choices=Etikettendruck.Ausgabe.choices, initial="PDF")
    ziel = forms.ChoiceField(label="Ziel", choices=[("datei", "Als Datei herunterladen")], initial="datei")

    def __init__(self, *args, kontext=None, drucker=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Etikettenvorlage.objects.filter(aktiv=True).select_related("format")
        if kontext:
            qs = qs.filter(kontext=kontext)
        self.fields["vorlage"].queryset = qs.order_by("-standard", "name")
        if drucker:
            self.fields["ziel"].choices = [("datei", "Als Datei herunterladen")] + [
                (str(d.pk), f"Drucker: {d.name}{' (ZPL)' if d.raw else ''}") for d in drucker]
            self.fields["ziel"].help_text = "Raw-/Zebra-Drucker erhalten automatisch ZPL."
        self._bootstrap()
