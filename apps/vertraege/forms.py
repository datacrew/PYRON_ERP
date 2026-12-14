from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Geschaeftspartner

from .models import Vertrag, Vertragsart, Vertragsfrist
from .services import STAMMFELDER


class VertragForm(ErpModelForm):
    feldhilfen = {
        "partner": "Pflicht bei Kunden- und Lieferantenverträgen (Kennzeichen Kunde bzw. Lieferant am Partner).",
        "laufzeit_monate": "Leer und ohne Laufzeitende = unbefristet.",
        "wiedervorlage": "Optionaler Termin zur Wiedervorlage – erscheint im Fristenkalender.",
        "vertraulich": "Vertraulich: nur Verantwortlicher, Ersteller, berechtigte Gruppen und Administratoren sehen "
                       "den Vertrag.",
    }

    class Meta:
        model = Vertrag
        fields = [*STAMMFELDER, "gruppen"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 3}),
                   "gruppen": forms.SelectMultiple(attrs={"size": 5})}

    def clean(self):
        daten = super().clean()
        if daten.get("gruppen") and not daten.get("vertraulich"):
            self.add_error("gruppen", "Berechtigte Gruppen nur bei vertraulichen Verträgen angeben.")
        return daten

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["partner"].queryset = Geschaeftspartner.objects.filter(aktiv=True).order_by("name")
        f["verantwortlich"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")
        arten = Vertragsart.objects.filter(aktiv=True)
        if self.instance.pk and self.instance.art_id:
            arten = Vertragsart.objects.filter(pk=self.instance.art_id) | arten
        f["art"].queryset = arten.order_by("sortierung", "bezeichnung")
        f["gruppen"].queryset = Group.objects.order_by("name")
        if self.instance.pk and self.instance.status != Vertrag.Status.ENTWURF:
            f["typ"].disabled = True


class KuendigungForm(ErpForm):
    durch = forms.ChoiceField(label="Gekündigt", choices=Vertrag.Kuendiger.choices)
    am = forms.DateField(label="Kündigung zugegangen am", initial=timezone.localdate)
    zum = forms.DateField(label="Wirksam zum", required=False,
                          help_text="Leer = nächstmöglicher fristgerechter Termin.")
    grund = forms.CharField(label="Grund / Bemerkung", max_length=300, required=False)


class VerlaengerungForm(ErpForm):
    monate = forms.IntegerField(label="Verlängern um (Monate)", min_value=1, max_value=600, required=False,
                                help_text="Leer = Verlängerungsmonate des Vertrags.")


class BeendenForm(ErpForm):
    datum = forms.DateField(label="Beendet zum", required=False,
                            help_text="Leer = Kündigungstermin bzw. Laufzeitende (höchstens heute).")
    grund = forms.CharField(label="Grund", max_length=300, required=False)


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)


class FristForm(ErpForm):
    art = forms.ChoiceField(label="Art", choices=[(Vertragsfrist.Art.SONSTIG, Vertragsfrist.Art.SONSTIG.label),
                                                  (Vertragsfrist.Art.WIEDERVORLAGE,
                                                   Vertragsfrist.Art.WIEDERVORLAGE.label)])
    datum = forms.DateField(label="Fristdatum")
    bezeichnung = forms.CharField(label="Bezeichnung", max_length=200)
    erinnern_ab = forms.DateField(label="Erinnern ab", required=False,
                                  help_text="Leer = Fristdatum minus Erinnerungstage des Vertrags.")
    bemerkung = forms.CharField(label="Bemerkung", max_length=300, required=False)


class DokumentUploadForm(ErpForm):
    datei = forms.FileField(label="Datei (PDF, Bild, Office)")
    titel = forms.CharField(label="Titel", max_length=200, required=False,
                            help_text="Leer = Vertragsnummer und Bezeichnung.")


class DokumentVerknuepfenForm(ErpForm):
    nummer = forms.CharField(label="DMS-Dokumentnummer", max_length=30)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)

    def clean_nummer(self):
        from apps.dms.models import Dokument

        nummer = self.cleaned_data["nummer"].strip()
        dok = Dokument.objects.filter(nummer__iexact=nummer).first()
        if dok is None:
            raise forms.ValidationError(f"DMS-Dokument „{nummer}“ nicht gefunden.")
        self.cleaned_data["dokument"] = dok
        return nummer


class VertragsartForm(ErpModelForm):
    class Meta:
        model = Vertragsart
        fields = ["code", "bezeichnung", "typ", "beschreibung", "aktiv", "sortierung"]

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()
