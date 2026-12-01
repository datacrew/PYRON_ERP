from django import forms
from django.forms import inlineformset_factory

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Artikel, Geschaeftspartner

from . import katalog
from .models import (
    Bestellanforderung, Bestellung, BestellPosition, Lieferantenartikel, Lieferantenpreisstaffel, Prognoseeinstellung,
)


class BestellungForm(ErpModelForm):
    feldhilfen = {
        'typ': 'Nach dem ersten Speichern nicht mehr änderbar.',
        'liefertermin': 'Gewünschter Liefertermin; Positionen können abweichende Termine haben.',
        'zahlungsbedingung': 'Leer = Zahlungsbedingung des Lieferanten.',
        'lieferbedingung': 'Incoterm bzw. Frachtvereinbarung, z. B. „frei Haus“.',
        'ihre_referenz': 'Angebotsnummer oder Ansprechpartner des Lieferanten.',
    }

    class Meta:
        model = Bestellung
        fields = ["typ", "lieferant", "datum", "liefertermin", "lieferort", "zahlungsbedingung", "lieferbedingung",
                  "ihre_referenz", "kopftext", "fusstext"]
        widgets = {"kopftext": forms.Textarea(attrs={"rows": 2}), "fusstext": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lieferant"].queryset = Geschaeftspartner.objects.filter(ist_lieferant=True, aktiv=True)
        if self.instance.pk:
            self.fields["typ"].disabled = True

    def clean(self):
        daten = super().clean()
        lieferant = daten.get("lieferant")
        if lieferant and not daten.get("zahlungsbedingung"):
            daten["zahlungsbedingung"] = lieferant.zahlungsbedingung
        return daten


class PositionForm(ErpModelForm):
    """Bestellposition; leere Felder kommen aus dem Lieferantenkatalog des Bestell-Lieferanten, sonst aus dem
    Artikelstamm. ``lieferant``/``datum``/``kopf_termin`` setzt die View über ``form_kwargs``."""
    feldhilfen = {
        'lieferanten_artikelnummer': 'Artikelnummer beim Lieferanten; leer = aus dem Lieferantenkatalog.',
        'einzelpreis': 'Netto je Einheit; leer = Staffelpreis aus dem Lieferantenkatalog zur Menge, sonst '
                       'Einkaufspreis aus dem Artikelstamm.',
        'liefertermin': 'Leer = Liefertermin aus dem Bestellkopf bzw. heute + Lieferzeit laut Katalog.',
    }

    class Meta:
        model = BestellPosition
        fields = ["artikel", "bezeichnung", "lieferanten_artikelnummer", "menge", "einheit", "einzelpreis",
                  "rabatt_prozent", "steuersatz", "liefertermin"]

    def __init__(self, *args, lieferant=None, datum=None, kopf_termin=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.lieferant, self.datum, self.kopf_termin = lieferant, datum, kopf_termin
        self.hinweise = []
        if not self.instance.pk:
            # Neue Zeilen: Preis/USt leer anzeigen (Modell-Default 0 bzw. 19), damit Katalog/Artikelstamm greifen
            for f in ("einzelpreis", "steuersatz"):
                self.initial.pop(f, None)
                self.fields[f].initial = None
        for f in ("einzelpreis", "steuersatz", "rabatt_prozent", "einheit", "menge"):
            self.fields[f].required = False
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).select_related("einheit", "steuersatz")

    def has_changed(self):
        # Neue Zeile ohne Artikel und Menge gilt als leer (Vorgabewerte wie USt/Rabatt zählen nicht).
        if not self.instance.pk and not any(self.data.get(self.add_prefix(f)) for f in ("artikel", "menge")):
            return False
        return super().has_changed()

    def _katalog(self, daten, artikel):
        """Übernahme aus dem Lieferantenkatalog (nur leere Felder; Staffelpreis bei Mengenänderung neu)."""
        eintrag = katalog.eintrag_fuer(self.lieferant, artikel, self.datum) if self.lieferant else None
        if eintrag is None:
            return
        menge = daten.get("menge") or 0
        daten["lieferanten_artikelnummer"] = (daten.get("lieferanten_artikelnummer")
                                              or eintrag.lieferanten_artikelnummer)
        daten["bezeichnung"] = daten.get("bezeichnung") or eintrag.lieferanten_bezeichnung
        if eintrag.waehrung == katalog.BESTELLWAEHRUNG:
            if daten.get("einzelpreis") is None:
                daten["einzelpreis"] = eintrag.preis_je_lagereinheit(menge)
            elif (self.instance.pk and "menge" in self.changed_data and "einzelpreis" not in self.changed_data
                  and self.initial.get("einzelpreis") is not None and self.initial.get("menge") is not None
                  and self.initial["einzelpreis"] == eintrag.preis_je_lagereinheit(self.initial["menge"])):
                # Preis stammte aus dem Katalog → Staffelpreis zur neuen Menge
                daten["einzelpreis"] = eintrag.preis_je_lagereinheit(menge)
        if not daten.get("liefertermin") and not self.kopf_termin and eintrag.lieferzeit_tage:
            daten["liefertermin"] = katalog.vorschlag(eintrag, menge or None)["liefertermin"]
        if menge:
            self.hinweise += [f"{artikel.artikelnummer}: {h}" for h in katalog.vorschlag(eintrag, menge)["hinweise"]]

    def clean(self):
        daten = super().clean()
        if not self.has_changed():
            return daten
        artikel = daten.get("artikel")
        if not artikel:
            self.add_error("artikel", "Bitte einen Artikel wählen.")
            return daten
        if not daten.get("menge") or daten["menge"] <= 0:
            self.add_error("menge", "Menge größer 0 angeben.")
        self._katalog(daten, artikel)
        daten["bezeichnung"] = daten.get("bezeichnung") or artikel.bezeichnung
        daten["einheit"] = daten.get("einheit") or artikel.einheit.code
        if daten.get("einzelpreis") is None:
            daten["einzelpreis"] = artikel.einkaufspreis
        if daten.get("steuersatz") is None:
            daten["steuersatz"] = artikel.steuersatz.satz
        if daten.get("rabatt_prozent") is None:
            daten["rabatt_prozent"] = 0
        for feld in ("bezeichnung", "einheit", "einzelpreis", "steuersatz", "rabatt_prozent",
                     "lieferanten_artikelnummer", "liefertermin"):
            setattr(self.instance, feld, daten.get(feld))
        return daten


PositionFormSet = inlineformset_factory(Bestellung, BestellPosition, form=PositionForm, extra=4, can_delete=True)


class StornoForm(forms.Form):
    grund = forms.CharField(label="Stornogrund", widget=forms.Textarea(attrs={"rows": 2, "class": "form-control"}))


class BanfForm(ErpModelForm):
    feldhilfen = {
        'bedarfstermin': 'Bis wann wird die Ware benötigt?',
        'begruendung': 'Kurz für den Einkauf: wofür und warum.',
    }

    class Meta:
        model = Bestellanforderung
        fields = ["artikel", "menge", "bedarfstermin", "begruendung"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True)


class BanfUebernahmeForm(ErpForm):
    lieferant = forms.ModelChoiceField(label="Lieferant",
                                       queryset=Geschaeftspartner.objects.filter(ist_lieferant=True, aktiv=True))


# ---------------------------------------------------------------- Lieferantenkatalog (Feature 6)

class LieferantenartikelForm(ErpModelForm):
    feldhilfen = {
        "lieferanten_artikelnummer": "Artikelnummer beim Lieferanten; wird in Bestellungen übernommen.",
        "lieferanten_bezeichnung": "Bezeichnung des Lieferanten; leer = Artikelbezeichnung.",
        "einkaufspreis": "Grundpreis netto je Preiseinheit (gilt, solange keine Staffel greift).",
        "waehrung": "ISO-Code, z. B. EUR. Nur EUR-Preise werden automatisch in Bestellungen übernommen.",
        "preiseinheit": "Preis gilt je dieser Anzahl Bestelleinheiten, z. B. 100 bei „je 100 Stück“.",
        "bestelleinheit": "Einheit beim Lieferanten, z. B. Karton; leer = Lagereinheit des Artikels.",
        "umrechnungsfaktor": "Lagereinheiten je Bestelleinheit, z. B. 1 Karton = 50 Stk → 50.",
        "mindestmenge": "In Bestelleinheit; die Bestellmaske weist auf Unterschreitungen hin.",
        "verpackungseinheit": "In Bestelleinheit; Bestellmengen sollten ein Vielfaches sein (0 = beliebig).",
        "lieferzeit_tage": "Kalendertage; Liefertermin-Vorschlag = heute + Lieferzeit.",
        "gueltig_ab": "Leer = unbegrenzt gültig seit jeher. Zeiträume eines Lieferanten/Artikels dürfen sich "
                      "nicht überschneiden.",
        "gueltig_bis": "Leer = unbegrenzt gültig.",
        "hauptlieferant": "Höchstens ein Hauptlieferant je Artikel – setzt das Kennzeichen bei anderen zurück. "
                          "Wird im Bestellvorschlag verwendet, wenn kein bevorzugter Lieferant gepflegt ist.",
        "aktiv": "Inaktive Einträge werden in Bestellungen nicht mehr vorgeschlagen.",
    }

    class Meta:
        model = Lieferantenartikel
        fields = ["lieferant", "artikel", "lieferanten_artikelnummer", "lieferanten_bezeichnung", "einkaufspreis",
                  "waehrung", "preiseinheit", "bestelleinheit", "umrechnungsfaktor", "mindestmenge",
                  "verpackungseinheit", "lieferzeit_tage", "gueltig_ab", "gueltig_bis", "hauptlieferant", "aktiv",
                  "bemerkung"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lieferant"].queryset = Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name")
        self.fields["artikel"].queryset = Artikel.objects.order_by("artikelnummer")

    def clean_waehrung(self):
        w = (self.cleaned_data.get("waehrung") or "").strip().upper()
        if len(w) != 3 or not w.isalpha():
            raise forms.ValidationError("Bitte einen dreistelligen Währungscode angeben, z. B. EUR.")
        return w

    def clean(self):
        daten = super().clean()
        for feld in ("preiseinheit", "umrechnungsfaktor"):
            if daten.get(feld) is not None and daten[feld] <= 0:
                self.add_error(feld, "Wert größer 0 angeben.")
        for feld in ("einkaufspreis", "mindestmenge", "verpackungseinheit"):
            if daten.get(feld) is not None and daten[feld] < 0:
                self.add_error(feld, "Negative Werte sind nicht zulässig.")
        ab, bis = daten.get("gueltig_ab"), daten.get("gueltig_bis")
        if ab and bis and bis < ab:
            self.add_error("gueltig_bis", "„Gültig bis“ liegt vor „Gültig ab“.")
        if daten.get("lieferant") and daten.get("artikel") and not self.errors:
            probe = Lieferantenartikel(pk=self.instance.pk, lieferant=daten["lieferant"], artikel=daten["artikel"],
                                       gueltig_ab=ab, gueltig_bis=bis)
            andere = katalog.ueberschneidung(probe)
            if andere:
                von = andere.gueltig_ab.strftime("%d.%m.%Y") if andere.gueltig_ab else "unbegrenzt"
                bis_t = andere.gueltig_bis.strftime("%d.%m.%Y") if andere.gueltig_bis else "unbegrenzt"
                raise forms.ValidationError(
                    f"Für diesen Lieferanten und Artikel gibt es bereits einen Eintrag im Zeitraum {von} bis "
                    f"{bis_t}. Bitte den Zeitraum anpassen oder den vorhandenen Eintrag bearbeiten.")
        return daten

    def save(self, commit=True):
        eintrag = super().save(commit)
        if commit:
            katalog.hauptlieferant_setzen(eintrag)
        return eintrag


class StaffelForm(ErpModelForm):
    class Meta:
        model = Lieferantenpreisstaffel
        fields = ["ab_menge", "preis"]

    def clean(self):
        daten = super().clean()
        if daten.get("ab_menge") is not None and daten["ab_menge"] <= 0:
            self.add_error("ab_menge", "Menge größer 0 angeben.")
        if daten.get("preis") is not None and daten["preis"] < 0:
            self.add_error("preis", "Negative Preise sind nicht zulässig.")
        return daten


class _StaffelBasisFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        gesehen = set()
        for f in self.forms:
            if not hasattr(f, "cleaned_data") or f.cleaned_data.get("DELETE") or not f.cleaned_data:
                continue
            ab = f.cleaned_data.get("ab_menge")
            if ab in gesehen:
                raise forms.ValidationError(f"Die Staffel „ab {ab}“ ist doppelt.")
            gesehen.add(ab)


StaffelFormSet = inlineformset_factory(Lieferantenartikel, Lieferantenpreisstaffel, form=StaffelForm,
                                       formset=_StaffelBasisFormSet, extra=3, can_delete=True)


class KatalogImportForm(ErpForm):
    lieferant = forms.ModelChoiceField(label="Lieferant", queryset=Geschaeftspartner.objects.filter(
        ist_lieferant=True, aktiv=True).order_by("name"), help_text="Die Preisliste gilt für diesen Lieferanten.")
    datei = forms.FileField(label="CSV-Datei", help_text="Semikolon-getrennt, erste Zeile mit Spaltennamen, "
                                                         "UTF-8 oder Windows-1252, höchstens 10 MB.")
    hintergrund = forms.BooleanField(label="Im Hintergrund ausführen", required=False,
                                     help_text="Ohne Vorschau über die Job-Queue; große Dateien (über 2.000 Zeilen) "
                                               "werden immer im Hintergrund importiert.")


# ---------------------------------------------------------------- Forecasting (Feature 12)

class PrognoseeinstellungForm(ErpModelForm):
    feldhilfen = {
        "methode": "Automatisch wählt das Verfahren mit der kleinsten Prognosegüte (MAPE) der letzten 12 Monate.",
    }

    class Meta:
        model = Prognoseeinstellung
        fields = ["methode", "perioden", "alpha", "aktiv"]


class VorschlagAendernForm(ErpForm):
    menge = forms.DecimalField(label="Menge", max_digits=14, decimal_places=3, min_value=0.001)
    lieferant = forms.ModelChoiceField(label="Lieferant", queryset=Geschaeftspartner.objects.none(), required=False,
                                       help_text="Leer lassen = Lieferant unverändert.")
    einzelpreis = forms.DecimalField(label="Einzelpreis", max_digits=14, decimal_places=4, min_value=0,
                                     required=False, help_text="Leer = Preis aus dem Lieferantenkatalog.")
    text = forms.CharField(label="Bemerkung (Protokoll)", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lieferant"].queryset = Geschaeftspartner.objects.filter(ist_lieferant=True, aktiv=True)


class VerwerfenForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300,
                            help_text="Pflichtangabe; der Artikel wird für einige Tage nicht erneut vorgeschlagen.")
