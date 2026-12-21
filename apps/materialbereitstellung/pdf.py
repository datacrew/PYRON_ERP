"""Druck der Bereitstellliste (Pickliste) mit Barcodes je Position (Code 128, Inhalt „BSP-<id>“)."""
from apps.produktion.pdf import _pdf, barcode_datauri

from . import services


def bereitstellliste_pdf(liste):
    positionen = services.positionen_mit_mengen(liste)
    for p in positionen:
        p.barcode = barcode_datauri(p.code)
        p.quellen = list(services.quell_bestaende(p)[:3]) if liste.ist_aktiv else []
    return _pdf("materialbereitstellung/pdf/bereitstellliste.html", {
        "liste": liste, "fa": liste.fertigungsauftrag, "positionen": positionen,
        "barcode": barcode_datauri(liste.nummer), "storniert": liste.status == liste.Status.STORNIERT,
    })
