from django.db.models import F

from apps.core.forms import ErpModelForm
from apps.einkauf.models import Bestellung
from apps.produktion.models import FAMaterial, Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel

from .models import Annahme, Szenario

A = Annahme.Art
FELDER_JE_ART = {
    A.MATERIAL: ["artikel", "bestellung", "verzug_tage"],
    A.ZUSATZSCHICHT: ["arbeitsplatz", "von", "bis", "stunden_je_tag"],
    A.AUSFALL: ["arbeitsplatz", "von", "bis", "stunden_je_tag"],
}


class SzenarioForm(ErpModelForm):
    class Meta:
        model = Szenario
        fields = ["bezeichnung", "von", "bis", "beschreibung"]

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „Von“ liegen.")
        return daten


class AnnahmeForm(ErpModelForm):
    """Eingabe einer Annahme; es werden nur die Felder der gewählten Art angezeigt."""

    class Meta:
        model = Annahme
        fields = ["artikel", "bestellung", "verzug_tage", "arbeitsplatz", "von", "bis", "stunden_je_tag", "bemerkung"]

    def __init__(self, *args, art, **kwargs):
        super().__init__(*args, **kwargs)
        self.art = art
        for name in list(self.fields):
            if name != "bemerkung" and name not in FELDER_JE_ART[art]:
                del self.fields[name]
        if "artikel" in self.fields:
            # Auswahl auf Material mit offenem Bedarf in offenen Fertigungsaufträgen begrenzen (plus bisheriger Wert)
            bedarf = FAMaterial.objects.filter(auftrag__status__in=Fertigungsauftrag.OFFENE_STATI,
                                               soll_menge__gt=F("entnommen_menge")).values("artikel_id")
            ids = set(bedarf.values_list("artikel_id", flat=True))
            if self.instance.artikel_id:
                ids.add(self.instance.artikel_id)
            self.fields["artikel"].queryset = Artikel.objects.filter(pk__in=ids).order_by("artikelnummer")
            self.fields["artikel"].required = True
            self.fields["artikel"].help_text = "Material mit offenem Bedarf in freigegebenen Fertigungsaufträgen."
            self.fields["artikel"].label_from_instance = lambda a: f"{a.artikelnummer} {a.bezeichnung}"
            self.fields["bestellung"].queryset = (
                Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG, status__in=Bestellung.OFFENE_STATI)
                .select_related("lieferant").order_by("-pk"))
            self.fields["bestellung"].label_from_instance = lambda b: f"{b.nummer or b.pk} – {b.lieferant}"
            self.fields["bestellung"].empty_label = "Alle offenen Bestellungen des Materials"
            self.fields["verzug_tage"].required = True
        if "arbeitsplatz" in self.fields:
            self.fields["arbeitsplatz"].queryset = Arbeitsplatz.objects.filter(aktiv=True).order_by("code")
            self.fields["arbeitsplatz"].label_from_instance = lambda ap: f"{ap.code} {ap.bezeichnung}"
            self.fields["von"].required = self.fields["bis"].required = True
            if art == A.AUSFALL:
                self.fields["arbeitsplatz"].required = True
                self.fields["arbeitsplatz"].help_text = "Arbeitsplatz, der ausfällt."
                self.fields["stunden_je_tag"].label = "Ausfallstunden je Tag"
                self.fields["stunden_je_tag"].help_text = "Leer = ganztägiger Ausfall."
            else:
                self.fields["arbeitsplatz"].empty_label = "Alle aktiven Arbeitsplätze"
                self.fields["stunden_je_tag"].label = "Zusätzliche Stunden je Tag"
                self.fields["stunden_je_tag"].required = True
                self.fields["stunden_je_tag"].help_text = ("Gilt an jedem Tag des Zeitraums, auch an sonst freien "
                                                           "Tagen (z. B. Samstagsschicht: nur den Samstag wählen).")

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „Von“ liegen.")
        return daten
