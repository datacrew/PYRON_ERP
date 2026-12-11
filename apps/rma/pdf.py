"""RMA-Beleg (interner Vorgangsbeleg mit Befund/Entscheidung) und Retourenschein (Begleitschein für den Kunden)
über WeasyPrint – Vorlagen templates/rma/pdf/beleg.html und retourenschein.html."""
from django.conf import settings
from django.template.loader import get_template
from django.utils.safestring import mark_safe

from apps.core.models import Mandant

BARCODE_B, BARCODE_H = 60, 14  # mm
QR = 26  # mm


def _barcode(wert):
    """Code 128 der RMA-Nummer (Scan am Wareneingang) als eingebettetes SVG."""
    from apps.etiketten import barcodes

    gruppe = barcodes.svg("code128", wert, 0, 0, BARCODE_B, BARCODE_H)
    return mark_safe(f'<svg xmlns="http://www.w3.org/2000/svg" width="{BARCODE_B}mm" height="{BARCODE_H}mm" '
                     f'viewBox="0 0 {BARCODE_B} {BARCODE_H}">{gruppe}</svg>')


def _qr(wert):
    from apps.etiketten import barcodes

    gruppe = barcodes.svg("qr", wert, 0, 0, QR, QR, klartext=False)
    return mark_safe(f'<svg xmlns="http://www.w3.org/2000/svg" width="{QR}mm" height="{QR}mm" '
                     f'viewBox="0 0 {QR} {QR}">{gruppe}</svg>')


def _laden(rueckgabe):
    return type(rueckgabe).objects.select_related(
        "kunde", "auftrag", "lieferung__beleg", "rechnung", "gutschrift", "ersatzauftrag", "lagerort",
        "genehmigt_von", "erstellt_von").prefetch_related(
        "kunde__adressen", "positionen__artikel", "positionen__charge", "positionen__grund",
        "positionen__lieferant", "positionen__abweichung").get(pk=rueckgabe.pk)


def _render(vorlage, rueckgabe):
    from weasyprint import HTML

    r = _laden(rueckgabe)
    html = get_template(vorlage).render({
        "r": r, "positionen": list(r.positionen.all()), "adresse": r.kunde.rechnungsadresse,
        "mandant": Mandant.aktuell(), "barcode": _barcode(r.nummer), "qr": _qr(r.nummer)})
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()


def rma_beleg_pdf(rueckgabe):
    return _render("rma/pdf/beleg.html", rueckgabe)


def retourenschein_pdf(rueckgabe):
    return _render("rma/pdf/retourenschein.html", rueckgabe)
