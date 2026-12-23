"""Formulare KI-Entwürfe & Aktionen: je Art ein Eingabeformular (Bezüge wählt immer der Mensch, gegen seine Rechte
gefiltert) und ein generisches Bearbeitungsformular für die Felder des Vorschlags."""
from django import forms
from django.utils import timezone

from apps.core.forms import BootstrapMixin

from .aktionen import TEXT_MAX
from .models import KiVorschlag

ART = KiVorschlag.Art


def _textfeld(label, pflicht=True, zeilen=6):
    return forms.CharField(label=label, required=pflicht, max_length=TEXT_MAX,
                           widget=forms.Textarea(attrs={"rows": zeilen}))


class _Basis(BootstrapMixin, forms.Form):
    titel = forms.CharField(label="Kurztitel (optional)", max_length=200, required=False,
                            help_text="Erscheint in der Vorschlagsliste.")

    def __init__(self, *args, user=None, art=None, **kwargs):
        self.user, self.art = user, art
        super().__init__(*args, **kwargs)
        self.fields["eingabe_text"] = _textfeld(art.eingabe_text_label, art.eingabe_text_pflicht)
        self.order_fields(["titel"] + [f for f in self.fields if f not in ("titel", "eingabe_text")] + ["eingabe_text"])
        self._bootstrap()

    def eingabe(self):
        """→ (Bezüge als JSON-fähiges dict, Titelvorschlag)."""
        return {}, self.cleaned_data.get("titel") or ""


class EmailForm(_Basis):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["eingabe_text"].help_text = ("Worum geht es? Optional die zu beantwortende E-Mail einfügen – ihr "
                                                 "Inhalt gilt als nicht vertrauenswürdig und kann keine Aktionen "
                                                 "auslösen.")


class SchichtZusammenfassungForm(_Basis):
    uebergabe = forms.ModelChoiceField(label="Schichtübergabe", queryset=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.schichtbuch import services as SB

        self.fields["uebergabe"].queryset = (SB.uebergaben_sichtbar(self.user)
                                             .select_related("schicht", "linie").order_by("-datum", "-pk"))
        self.fields["uebergabe"].label_from_instance = (
            lambda u: f"{u.nummer or 'Entwurf'} – {u.datum:%d.%m.%Y} {u.schicht.bezeichnung}"
                      f"{' / ' + u.linie.code if u.linie_id else ''}")

    def eingabe(self):
        u = self.cleaned_data["uebergabe"]
        text = f"{u.nummer or 'Entwurf #' + str(u.pk)} ({u.datum:%d.%m.%Y})"
        return ({"uebergabe": u.pk, "uebergabe_text": text, "datum": u.datum.isoformat(),
                 "schicht_text": u.schicht.bezeichnung, "linie_text": u.linie.code if u.linie_id else ""},
                self.cleaned_data.get("titel") or f"Zusammenfassung Übergabe {text}")


class SchichtbuchForm(_Basis):
    datum = forms.DateField(label="Schichtdatum", widget=forms.DateInput(attrs={"type": "date"}))
    schicht = forms.ModelChoiceField(label="Schicht", queryset=None)
    linie = forms.ModelChoiceField(label="Produktionslinie", queryset=None, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.hallenmonitor.models import Produktionslinie
        from apps.schichtbuch import services as SB
        from apps.schichtbuch.models import Schicht

        self.fields["schicht"].queryset = Schicht.objects.filter(aktiv=True).order_by("reihenfolge", "code")
        self.fields["linie"].queryset = Produktionslinie.objects.filter(aktiv=True).order_by("code")
        if not self.is_bound:
            schicht, datum = SB.aktuelle_schicht()
            self.initial.setdefault("datum", datum or timezone.localdate())
            if schicht:
                self.initial.setdefault("schicht", schicht.pk)

    def eingabe(self):
        d = self.cleaned_data
        return ({"datum": d["datum"].isoformat(), "schicht": d["schicht"].pk, "schicht_text": d["schicht"].bezeichnung,
                 "linie": d["linie"].pk if d["linie"] else None, "linie_text": d["linie"].code if d["linie"] else ""},
                d.get("titel") or "Schichtbuch-Eintrag")


class AenderungsantragForm(_Basis):
    artikelnummer = forms.CharField(label="Erzeugnis (Artikelnummer)", max_length=50,
                                    help_text="Fertigartikel, Halbzeug oder Werkzeug.")
    stueckliste = forms.BooleanField(label="Stückliste ändern", required=False, initial=True)
    arbeitsplan = forms.BooleanField(label="Arbeitsplan ändern", required=False)

    def clean_artikelnummer(self):
        from apps.stammdaten.models import Artikel

        nr = self.cleaned_data["artikelnummer"].strip()
        artikel = Artikel.objects.filter(artikelnummer__iexact=nr).first()
        if artikel is None:
            raise forms.ValidationError(f"Artikel „{nr}“ nicht gefunden.")
        if artikel.art not in (Artikel.Art.FERTIGARTIKEL, Artikel.Art.HALBZEUG, Artikel.Art.WERKZEUG):
            raise forms.ValidationError("Änderungsanträge gibt es nur für Fertigartikel, Halbzeuge und Werkzeuge.")
        self.artikel = artikel
        return nr

    def clean(self):
        d = super().clean()
        if not d.get("stueckliste") and not d.get("arbeitsplan"):
            raise forms.ValidationError("Bitte Stückliste und/oder Arbeitsplan auswählen.")
        return d

    def eingabe(self):
        a, d = self.artikel, self.cleaned_data
        return ({"artikel": a.pk, "artikel_text": f"{a.artikelnummer} – {a.bezeichnung}",
                 "stueckliste": bool(d.get("stueckliste")), "arbeitsplan": bool(d.get("arbeitsplan"))},
                d.get("titel") or f"Änderungsantrag {a.artikelnummer}")


EINGABE_FORMULARE = {
    ART.EMAIL_ENTWURF: EmailForm,
    ART.SCHICHT_ZUSAMMENFASSUNG: SchichtZusammenfassungForm,
    ART.SCHICHTBUCH_EINTRAG: SchichtbuchForm,
    ART.AENDERUNGSANTRAG: AenderungsantragForm,
}


class VorschlagForm(BootstrapMixin, forms.Form):
    """Felder des Vorschlags (nur Text und feste Auswahlwerte der Art)."""
    titel = forms.CharField(label="Kurztitel", max_length=200)

    def __init__(self, *args, art=None, **kwargs):
        super().__init__(*args, **kwargs)
        for f in art.felder:
            if f.auswahl:
                feld = forms.ChoiceField(label=f.label, choices=f.auswahl, required=f.pflicht)
            elif f.max_laenge:
                feld = forms.CharField(label=f.label, max_length=f.max_laenge, required=f.pflicht)
            else:
                feld = _textfeld(f.label, f.pflicht, zeilen=10)
            feld.help_text = f.hilfe
            self.fields[f"feld_{f.name}"] = feld
        self._bootstrap()

    def daten(self):
        return {k[5:]: v for k, v in self.cleaned_data.items() if k.startswith("feld_")}
