from django import forms

from apps.core.forms import ErpForm, ErpModelForm

from . import kategorien as K
from .models import KiAnbieter, KiProtokoll


class AnbieterForm(ErpModelForm):
    """Der API-Schlüssel wird nie zurück ins Formular geschrieben: leeres Feld = gespeicherten Wert behalten.

    Freigabe/Deaktivierung erfolgt bewusst nicht hier, sondern über eigene Schaltflächen (Freigabe nur nach
    erfolgreichem Verbindungstest).
    """

    datenkategorien = forms.MultipleChoiceField(
        label="Freigegebene Datenkategorien", required=False, choices=K.AUSWAHL,
        widget=forms.CheckboxSelectMultiple,
        help_text="Nur Daten dieser Kategorien dürfen an den Anbieter übermittelt werden. Ohne Auswahl ist nur der "
                  "Verbindungstest möglich.")
    schluessel_loeschen = forms.BooleanField(label="Gespeicherten API-Schlüssel löschen", required=False)

    class Meta:
        model = KiAnbieter
        fields = ["name", "art", "standard", "basis_url", "modell", "api_version", "organisation", "api_schluessel",
                  "schluessel_env", "verarbeitungsort", "datenkategorien", "avv_geprueft", "datenschutz_hinweis",
                  "timeout", "max_tokens", "temperatur"]
        widgets = {"api_schluessel": forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
                   "datenschutz_hinweis": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        gesetzt = bool(self.instance.pk and self.instance.api_schluessel)
        self.fields["api_schluessel"].required = False
        self.fields["api_schluessel"].help_text = ("Gespeichert – leer lassen, um den Schlüssel zu behalten." if gesetzt
                                                   else "Wird verschlüsselt gespeichert und nie angezeigt.")
        if not gesetzt:
            del self.fields["schluessel_loeschen"]  # nur anbieten, wenn ein Schlüssel gespeichert ist
        self.fields["datenkategorien"].widget.attrs.pop("class", None)  # Checkboxen ohne form-control
        self._alt_schluessel = self.instance.api_schluessel if self.instance.pk else ""
        self._alt_verbindung = ({f: getattr(self.instance, f) for f in ("art", "basis_url", "modell", "api_version",
                                                                         "organisation", "schluessel_env",
                                                                         "verarbeitungsort")}
                                if self.instance.pk else None)

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean(self):
        daten = super().clean()
        if not daten.get("api_schluessel"):
            daten["api_schluessel"] = "" if daten.get("schluessel_loeschen") else self._alt_schluessel
            self.instance.api_schluessel = daten["api_schluessel"]
        return daten

    def verbindung_geaendert(self):
        """True, wenn sich Verbindungsdaten geändert haben (dann neuer Test und neue Freigabe nötig)."""
        if self._alt_verbindung is None:
            return True
        if any(self.cleaned_data.get(f, getattr(self.instance, f)) != alt for f, alt in self._alt_verbindung.items()):
            return True
        return (self.cleaned_data.get("api_schluessel") or "") != (self._alt_schluessel or "")


class ProtokollFilter(ErpForm):
    q = forms.CharField(label="Suche", required=False,
                        widget=forms.TextInput(attrs={"placeholder": "Zweck, Benutzer, Meldung …"}))
    status = forms.ChoiceField(label="Status", required=False, choices=[("", "Alle Status")] + KiProtokoll.Status.choices)
    anbieter = forms.ModelChoiceField(label="Anbieter", required=False, queryset=KiAnbieter.objects.all(),
                                      empty_label="Alle Anbieter")
    von = forms.DateField(label="Von", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    bis = forms.DateField(label="Bis", required=False, widget=forms.DateInput(attrs={"type": "date"}))
