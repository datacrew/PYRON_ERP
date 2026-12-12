from django import forms

from apps.core.forms import ErpForm, ErpModelForm

from .models import OSS_LAENDER, Steuerzuordnung, UStEinstellung, UStMeldung

PERIODEN = [(i, f"{i:02d}") for i in range(1, 13)]


class MeldungNeuForm(ErpForm):
    art = forms.ChoiceField(label="Meldung", choices=UStMeldung.Art.choices)
    jahr = forms.IntegerField(label="Jahr", min_value=2000, max_value=2100)
    periode = forms.TypedChoiceField(label="Monat bzw. Quartal (1–4)", choices=PERIODEN, coerce=int,
                                     help_text="Zeitraumtyp gemäß Einstellungen; OSS immer vierteljährlich.")


class FreigabeForm(ErpForm):
    stb_name = forms.CharField(label="Freigegeben durch (Steuerberater)", max_length=120)
    stb_datum = forms.DateField(label="Datum der Freigabe", widget=forms.DateInput(attrs={"type": "date"}))
    stb_vermerk = forms.CharField(label="Vermerk (z. B. per E-Mail vom …)", max_length=500, required=False)


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)


class AbgabeForm(ErpForm):
    uebermittelt_am = forms.DateField(label="Übermittelt am", required=False,
                                      widget=forms.DateInput(attrs={"type": "date"}),
                                      help_text="Leer = heute.")
    transferticket = forms.CharField(label="Transferticket / Eingangsbestätigung", max_length=60, required=False)


class EinstellungForm(ErpModelForm):
    class Meta:
        model = UStEinstellung
        fields = ["steuernummer", "voranmeldung_quartal", "dauerfristverlaengerung", "zm_quartal", "oss_teilnahme",
                  "berater_name", "berater_nummer", "testmerker"]

    def clean_steuernummer(self):
        return "".join(c for c in (self.cleaned_data.get("steuernummer") or "") if c.isdigit())


class ZuordnungForm(ErpForm):
    zm_art = forms.ChoiceField(label="ZM-Art", choices=Steuerzuordnung.ZMArt.choices, required=False)
    oss_land = forms.ChoiceField(label="OSS-Land", choices=[("", "kein OSS")] + [(x, x) for x in OSS_LAENDER],
                                 required=False)
