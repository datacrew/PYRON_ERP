"""Formulare der Marktplatz-Anbindung. Geheimnisse werden nie wieder angezeigt (leer = unverändert)."""
from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.lager.models import Lagerort
from apps.postfach.krypto import maskieren
from apps.stammdaten.models import Artikel, Geschaeftspartner

from .models import KanalArtikel, Verkaufskanal

GEHEIME_FELDER = ("zugangstoken", "client_secret", "webhook_geheimnis")


class KanalForm(ErpModelForm):
    zugangstoken = forms.CharField(label="Zugangstoken", required=False, strip=True,
                                   widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}))
    client_secret = forms.CharField(label="Client-Secret", required=False, strip=True,
                                    widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}))
    webhook_geheimnis = forms.CharField(label="Webhook-Geheimnis", required=False, strip=True,
                                        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}))
    geheimnisse_entfernen = forms.BooleanField(
        label="Gespeicherte Geheimnisse entfernen", required=False,
        help_text="Löscht Token, Client-Secret und Webhook-Geheimnis aus der Datenbank (z. B. nach Umstellung auf "
                  "Umgebungsvariablen).")

    class Meta:
        model = Verkaufskanal
        fields = ["name", "typ", "aktiv", "basis_url", "konto_kennung", "client_id", "marktplatz_id", "standort_id",
                  "api_version", "env_praefix", "standard_kunde", "zahlungsbedingung", "lagerort", "versandartikel",
                  "preise_brutto", "auto_bestaetigen", "bestand_sync_aktiv", "bestand_puffer", "versand_melden",
                  "versand_ohne_tracking", "versanddienstleister", "intervall_bestellungen", "intervall_bestand",
                  "bestellungen_seit"]
        widgets = {"bestellungen_seit": forms.DateTimeInput(attrs={"type": "datetime-local"},
                                                             format="%Y-%m-%dT%H:%M")}

    # Felder je Abschnitt (Progressive Disclosure im Template)
    ABSCHNITTE = [
        ("Allgemein", ["name", "typ", "aktiv"]),
        ("Verbindung", ["basis_url", "konto_kennung", "client_id", "marktplatz_id", "standort_id", "api_version"]),
        ("Zugangsdaten", ["env_praefix", "zugangstoken", "client_secret", "webhook_geheimnis",
                          "geheimnisse_entfernen"]),
        ("Abbildung im ERP", ["standard_kunde", "zahlungsbedingung", "versandartikel", "preise_brutto",
                              "auto_bestaetigen"]),
        ("Bestand", ["bestand_sync_aktiv", "lagerort", "bestand_puffer", "intervall_bestand"]),
        ("Bestellungen & Versand", ["intervall_bestellungen", "bestellungen_seit", "versand_melden",
                                    "versand_ohne_tracking", "versanddienstleister"]),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["standard_kunde"].queryset = Geschaeftspartner.objects.filter(ist_kunde=True, aktiv=True).order_by("name")
        f["standard_kunde"].empty_label = "– je Käufer eigener Kunde –"
        f["versandartikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
        f["lagerort"].queryset = Lagerort.objects.filter(aktiv=True).order_by("code")
        f["lagerort"].empty_label = "– alle Lagerorte –"
        f["bestellungen_seit"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"]
        for name in GEHEIME_FELDER:
            gespeichert = getattr(self.instance, name, "") if self.instance.pk else ""
            modellhilfe = Verkaufskanal._meta.get_field(name).help_text
            f[name].help_text = f"{modellhilfe} · Gespeichert: {maskieren(gespeichert)} · leer lassen = unverändert"
        if not self.instance.pk:
            del f["geheimnisse_entfernen"]

    def abschnitte(self):
        return [(titel, [self[n] for n in namen if n in self.fields]) for titel, namen in self.ABSCHNITTE]

    def save(self, commit=True):
        kanal = super().save(commit=False)
        if self.cleaned_data.get("geheimnisse_entfernen"):
            for name in GEHEIME_FELDER:
                setattr(kanal, name, "")
        for name in GEHEIME_FELDER:
            if self.cleaned_data.get(name):
                setattr(kanal, name, self.cleaned_data[name])
        if commit:
            kanal.save()
        return kanal


class KanalArtikelForm(ErpModelForm):
    feldhilfen = {
        "sku": "Exakt wie im Shop/Marktplatz (Groß-/Kleinschreibung beachten).",
        "bestand_melden": "Aus = Bestand dieses Artikels wird nicht an den Kanal gemeldet.",
        "aktiv": "Inaktive Zuordnungen führen bei neuen Bestellungen zu einem Klärfall.",
    }

    class Meta:
        model = KanalArtikel
        fields = ["kanal", "sku", "artikel", "listing_id", "aktiv", "bestand_melden"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
        if self.instance.pk:
            self.fields["kanal"].disabled = True


class ZuordnenForm(ErpForm):
    artikel = forms.ModelChoiceField(label="Artikel", queryset=Artikel.objects.none(),
                                     help_text="Die SKU wird diesem Artikel dauerhaft zugeordnet; wartende "
                                               "Bestellungen werden anschließend erneut verarbeitet.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
        self._bootstrap()


class TrackingForm(ErpForm):
    trackingnummer = forms.CharField(label="Trackingnummer", max_length=100, required=False)
    versanddienstleister = forms.CharField(label="Versanddienstleister", max_length=50, required=False)
