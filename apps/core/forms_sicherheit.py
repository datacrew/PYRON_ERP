"""Formulare der Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10)."""
from django import forms
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Group

from .forms import BootstrapMixin, ErpForm, ErpModelForm
from .models_sicherheit import Sicherheitsrichtlinie


class CodeForm(ErpForm):
    code = forms.CharField(label="Code", max_length=20, strip=True,
                           help_text="6-stelliger Code aus der Authenticator-App oder ein Wiederherstellungscode.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].widget.attrs.update({"autocomplete": "one-time-code", "inputmode": "text",
                                                 "autofocus": True, "class": "form-control form-control-lg"})


class EinrichtenForm(ErpForm):
    code = forms.CharField(label="Code aus der App", max_length=10, strip=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].widget.attrs.update({"autocomplete": "one-time-code", "inputmode": "numeric",
                                                 "pattern": "[0-9 ]*", "class": "form-control form-control-lg"})


class GeraetNeuForm(ErpForm):
    name = forms.CharField(label="Bezeichnung des Geräts", max_length=80, initial="Authenticator-App",
                           help_text="z. B. „Diensthandy“ – hilft beim späteren Entfernen.")


class PasswortBestaetigenForm(ErpForm):
    passwort = forms.CharField(label="Aktuelles Passwort zur Bestätigung", widget=forms.PasswordInput(
        attrs={"autocomplete": "current-password"}))


class ErpPasswortAendernForm(BootstrapMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class RichtlinieForm(ErpModelForm):
    zwei_faktor_gruppen = forms.ModelMultipleChoiceField(
        queryset=Group.objects.order_by("name"), required=False, widget=forms.CheckboxSelectMultiple,
        label="2FA-Pflicht für Berechtigungsprofile")

    class Meta:
        model = Sicherheitsrichtlinie
        fields = ["passwort_min_laenge", "passwort_zeichenklassen", "passwort_historie", "passwort_max_alter_tage",
                  "sperre_fehlversuche", "sperre_minuten", "zwei_faktor_superuser", "zwei_faktor_gruppen",
                  "zwei_faktor_frist_tage"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["zwei_faktor_gruppen"].widget.attrs["class"] = "form-check-input"


class AktionGrundForm(ErpForm):
    grund = forms.CharField(label="Grund (für das Sicherheitsprotokoll)", max_length=200, required=False)
