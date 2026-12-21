from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.core.forms import ErpForm, ErpModelForm
from apps.ki import kategorien as K

from . import werkzeuge as W
from .models import FREIGEBBARE_KATEGORIEN, McpProtokoll, McpZugang


def max_gueltig_tage():
    return int(getattr(settings, "ERP_MCP_MAX_GUELTIG_TAGE", 365))


class ZugangForm(ErpModelForm):
    """Anlage/Änderung eines MCP-Zugangs. Der Benutzer ist nach der Anlage nicht mehr änderbar (neuer Zugang nötig)."""

    werkzeuge = forms.MultipleChoiceField(
        label="Freigegebene Funktionen", required=False, choices=W.AUSWAHL, widget=forms.CheckboxSelectMultiple,
        help_text="Der Client sieht und nutzt nur diese Funktionen – und davon nur die, deren Datenbereiche "
                  "freigegeben sind und deren Modul der Benutzer lesen darf.")
    datenkategorien = forms.MultipleChoiceField(
        label="Freigegebene Datenbereiche", required=False, widget=forms.CheckboxSelectMultiple,
        choices=[(c, K.name(c)) for c in FREIGEBBARE_KATEGORIEN],
        help_text="Personal-, Finanz-, Dokument-/E-Mail-Daten und der Geschäftspartnerstamm sind über MCP "
                  "grundsätzlich gesperrt.")

    class Meta:
        model = McpZugang
        fields = ["name", "benutzer", "beschreibung", "werkzeuge", "datenkategorien", "datenschutz_geprueft",
                  "erlaubte_netze", "gueltig_bis"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in ("werkzeuge", "datenkategorien"):
            self.fields[f].widget.attrs.pop("class", None)
        if self.instance.pk:
            self.fields["benutzer"].disabled = True
            self.fields["benutzer"].help_text = "Nicht änderbar – für einen anderen Benutzer einen neuen Zugang anlegen."
        else:
            self.fields["benutzer"].queryset = (get_user_model().objects.filter(is_active=True, is_superuser=False)
                                                .order_by("username"))
            self.initial.setdefault("gueltig_bis", timezone.localdate() + timedelta(
                days=int(getattr(settings, "ERP_MCP_GUELTIG_TAGE", 90))))

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_gueltig_bis(self):
        tag = self.cleaned_data["gueltig_bis"]
        heute = timezone.localdate()
        if tag < heute:
            raise forms.ValidationError("Das Ablaufdatum darf nicht in der Vergangenheit liegen.")
        if tag > heute + timedelta(days=max_gueltig_tage()):
            raise forms.ValidationError(f"Höchstens {max_gueltig_tage()} Tage im Voraus (ERP_MCP_MAX_GUELTIG_TAGE).")
        return tag


class WiderrufForm(ErpForm):
    grund = forms.CharField(label="Grund des Widerrufs", max_length=300)


class ProtokollFilter(ErpForm):
    q = forms.CharField(label="Suche", required=False,
                        widget=forms.TextInput(attrs={"placeholder": "Zugang, Benutzer, Funktion, Meldung ..."}))
    ereignis = forms.ChoiceField(label="Ereignis", required=False,
                                 choices=[("", "Alle Ereignisse")] + McpProtokoll.Ereignis.choices)
    sicherheit = forms.BooleanField(label="Nur sicherheitsrelevante", required=False)
