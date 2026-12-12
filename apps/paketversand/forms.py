"""Formulare Paketversand: Sendungserfassung (Kopf/Empfänger) und Pflege der Versanddienstleister."""
from django import forms

from apps.core.forms import ErpForm, ErpModelForm

from .models import Etikettformat, Versanddienstleister

GEHEIM = ("passwort", "api_schluessel", "api_geheimnis")


class SendungForm(ErpForm):
    dienstleister = forms.ModelChoiceField(Versanddienstleister.objects.none(), label="Versanddienstleister")
    produkt = forms.CharField(label="Produkt", max_length=30, required=False,
                              help_text="Leer = Standardprodukt des Dienstleisters.")
    etikett_format = forms.ChoiceField(label="Etikettformat", choices=[("", "Standard des Dienstleisters")]
                                       + list(Etikettformat.choices), required=False)
    name = forms.CharField(label="Empfänger", max_length=200)
    zusatz = forms.CharField(label="Adresszusatz", max_length=100, required=False)
    strasse = forms.CharField(label="Straße und Hausnummer", max_length=200)
    plz = forms.CharField(label="PLZ", max_length=10)
    ort = forms.CharField(label="Ort", max_length=100)
    land = forms.CharField(label="Land (ISO, z. B. DE)", max_length=2, min_length=2)
    email = forms.EmailField(label="E-Mail (Zustellbenachrichtigung)", required=False)
    telefon = forms.CharField(label="Telefon", max_length=40, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dienstleister"].queryset = Versanddienstleister.objects.filter(aktiv=True).order_by(
            "reihenfolge", "code")

    def clean_land(self):
        return self.cleaned_data["land"].strip().upper()

    def empfaenger(self):
        d = self.cleaned_data
        return {k: d.get(k, "") for k in ("name", "zusatz", "strasse", "plz", "ort", "land", "email", "telefon")}


class DienstleisterForm(ErpModelForm):
    """Zugangsdaten werden verschlüsselt gespeichert und nie wieder angezeigt; leeres Feld = unverändert."""

    passwort = forms.CharField(label="Passwort", required=False, strip=False,
                               widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))
    api_schluessel = forms.CharField(label="API-Schlüssel / Client-ID", required=False,
                                     widget=forms.PasswordInput(render_value=False,
                                                                attrs={"autocomplete": "new-password"}))
    api_geheimnis = forms.CharField(label="API-Geheimnis / Client-Secret", required=False,
                                    widget=forms.PasswordInput(render_value=False,
                                                               attrs={"autocomplete": "new-password"}))
    geheim_loeschen = forms.BooleanField(label="Gespeicherte Geheimnisse löschen", required=False)

    class Meta:
        model = Versanddienstleister
        fields = ["name", "adapter", "sandbox", "api_url", "benutzername", "passwort", "api_schluessel",
                  "api_geheimnis", "kundennummer", "abrechnungsnummer", "produkt", "etikett_format",
                  "etikettenvorlage", "tracking_url", "max_gewicht_kg", "reihenfolge", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for feld in GEHEIM:
            quelle = self.instance.zugang_quelle(feld) if self.instance.pk else "–"
            self.fields[feld].help_text = f"Aktuell: {quelle}. Leer lassen = unverändert."
            self.initial[feld] = ""
        from apps.etiketten.models import Etikettenvorlage

        self.fields["etikettenvorlage"].queryset = Etikettenvorlage.objects.filter(
            kontext="VERSAND", aktiv=True).order_by("name")
        self.fields["etikettenvorlage"].empty_label = "Standardvorlage „Versandetikett“"

    def clean_tracking_url(self):
        url = self.cleaned_data["tracking_url"].strip()
        if url and "{nummer}" not in url:
            raise forms.ValidationError("Der Link muss den Platzhalter {nummer} enthalten.")
        if url and not url.startswith(("https://", "http://")):
            raise forms.ValidationError("Der Link muss mit https:// beginnen.")
        return url

    def _post_clean(self):
        # Geheimnisse: leere Eingabe = alten Wert behalten (ModelForm würde sonst überschreiben)
        alt = {f: getattr(self.instance, f) for f in GEHEIM} if self.instance.pk else {}
        super()._post_clean()
        for f in GEHEIM:
            if self.cleaned_data.get("geheim_loeschen"):
                setattr(self.instance, f, "")
            elif not self.cleaned_data.get(f):
                setattr(self.instance, f, alt.get(f, ""))

    def geaenderte_felder(self):
        felder = [f for f in self.changed_data if f not in GEHEIM and f != "geheim_loeschen"]
        felder += [f for f in GEHEIM if self.cleaned_data.get(f)]
        if self.cleaned_data.get("geheim_loeschen"):
            felder += [f"{f} (gelöscht)" for f in GEHEIM]
        return felder
