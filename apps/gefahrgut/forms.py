from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Artikel

from .models import UEBERNAHME_FELDER, ArtikelGefahrgut, DienstleisterFreigabe, Sprache, UNNummer

ADR_FELDER = ["un_nummer", "benennung", "klasse", "klassifizierungscode", "nebengefahren", "verpackungsgruppe",
              "gefahrzettel", "tunnelcode", "befoerderungskategorie", "lq_grenze", "lq_einheit", "eq_code",
              "umweltgefaehrdend", "sondervorschriften"]


class UNNummerForm(ErpModelForm):
    class Meta:
        model = UNNummer
        fields = ADR_FELDER + ["variante", "aktiv", "bemerkung"]

    def clean_benennung(self):
        return self.cleaned_data["benennung"].strip().upper()


class UNImportForm(ErpForm):
    datei = forms.FileField(label="CSV-Datei", help_text="Spalten siehe Vorlage; Trenner „;“ oder „,“, UTF-8.")


class ArtikelGefahrgutForm(ErpModelForm):
    uebernehmen = forms.BooleanField(label="ADR-Angaben aus dem UN-Stamm übernehmen", required=False, initial=True,
                                     help_text="Überschreibt die ADR-Felder unten mit dem gewählten UN-Eintrag.")

    class Meta:
        model = ArtikelGefahrgut
        fields = ["artikel", "un_eintrag", "uebernehmen"] + ADR_FELDER + [
            "technische_benennung", "menge_je_einheit", "mengeneinheit", "brutto_kg_je_einheit", "verpackung", "lq",
            "eq", "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["un_eintrag"].queryset = UNNummer.objects.filter(aktiv=True).order_by("un_nummer")
        if self.instance.pk:
            del self.fields["artikel"]
            self.fields["uebernehmen"].initial = False
        else:
            self.fields["artikel"].queryset = (Artikel.objects.filter(aktiv=True, gefahrgut__isnull=True)
                                               .order_by("artikelnummer"))
        for f in UEBERNAHME_FELDER:
            self.fields[f].required = False

    def clean(self):
        d = super().clean()
        eintrag = d.get("un_eintrag")
        if d.get("uebernehmen"):
            if not eintrag:
                self.add_error("un_eintrag", "Zum Übernehmen bitte einen Eintrag aus dem UN-Stamm wählen.")
                return d
            for f in UEBERNAHME_FELDER:
                d[f] = getattr(eintrag, f)
                if f in self.errors:
                    del self.errors[f]
        else:
            for f in ("un_nummer", "benennung", "klasse"):
                if not d.get(f) and f not in self.errors:
                    self.add_error(f, "Pflichtfeld (oder aus dem UN-Stamm übernehmen).")
            if d.get("befoerderungskategorie") is None:
                d["befoerderungskategorie"] = 3
                self.add_error("befoerderungskategorie", "Pflichtfeld.")
        for f in ("verpackungsgruppe", "tunnelcode", "nebengefahren", "gefahrzettel", "klassifizierungscode",
                  "sondervorschriften"):
            d[f] = d.get(f) or ""
        d["lq_einheit"] = d.get("lq_einheit") or "L"
        d["eq_code"] = d.get("eq_code") or "E0"
        d["umweltgefaehrdend"] = bool(d.get("umweltgefaehrdend"))
        return d


class SDBForm(ErpForm):
    artikel = forms.ModelChoiceField(Artikel.objects.none(), label="Artikel")
    datei = forms.FileField(label="Sicherheitsdatenblatt (PDF)")
    version = forms.CharField(label="Version", max_length=30)
    ausgabedatum = forms.DateField(label="Ausgabedatum / überarbeitet am")
    sprache = forms.ChoiceField(label="Sprache", choices=Sprache.choices, initial="de")
    gueltig_bis = forms.DateField(label="Gültig bis", required=False,
                                  help_text="Leer = Ausgabedatum + Überprüfungsintervall.")
    ueberpruefung_monate = forms.IntegerField(label="Überprüfungsintervall (Monate)", required=False, min_value=1,
                                              max_value=120, help_text="Leer = Standard (36 Monate).")
    hersteller = forms.CharField(label="Hersteller/Lieferant", max_length=200, required=False)
    bemerkung = forms.CharField(label="Bemerkung", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")


class StornoForm(ErpForm):
    grund = forms.CharField(label="Stornogrund", max_length=300)


class FreigabeForm(ErpModelForm):
    class Meta:
        model = DienstleisterFreigabe
        fields = ["gefahrgut_erlaubt", "lq_erlaubt", "eq_erlaubt", "bemerkung"]
