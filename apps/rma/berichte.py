"""Standardberichte Retouren/RMA (nur lesend): Rückgabequote je Artikel und Kunde, Rückgabegründe."""
from apps.reporting.registry import Spalte, bericht

from . import services


@bericht("rma.quote_artikel", "Rückgabequote je Artikel", modul="rma", filter=["von", "bis", "kunde", "artikel"],
         spalten=[Spalte("artikelnummer", "Artikel"), Spalte("bezeichnung", "Bezeichnung"),
                  Spalte("geliefert", "Geliefert", "zahl", summe=True),
                  Spalte("retourniert", "Retourniert", "zahl", summe=True), Spalte("quote", "Quote", "prozent"),
                  Spalte("rueckgaben", "Retouren", "zahl", summe=True)],
         beschreibung="Retournierte Menge (Retouren im Zeitraum, ohne stornierte/abgelehnte) im Verhältnis zur "
                      "gelieferten Menge (gebuchte Lieferscheine im Zeitraum)")
def quote_artikel(f):
    return {"zeilen": services.quote_je_artikel(f["von"], f["bis"], f.get("kunde"), f.get("artikel"))}


@bericht("rma.quote_kunde", "Retouren je Kunde", modul="rma", filter=["von", "bis", "kunde"],
         spalten=[Spalte("kunde", "Kunde"), Spalte("rueckgaben", "Retouren", "zahl", summe=True),
                  Spalte("lieferungen", "Lieferscheine", "zahl", summe=True),
                  Spalte("geliefert", "Geliefert", "zahl", summe=True),
                  Spalte("retourniert", "Retourniert", "zahl", summe=True), Spalte("quote", "Quote", "prozent"),
                  Spalte("warenwert", "Warenwert", "geld", summe=True),
                  Spalte("gutschrift", "Gutschriften", "geld", summe=True),
                  Spalte("kosten", "Kosten", "geld", summe=True)],
         beschreibung="Retouren im Zeitraum je Kunde mit Rückgabequote (Menge), Warenwert, Gutschriften und Kosten")
def quote_kunde(f):
    return {"zeilen": services.quote_je_kunde(f["von"], f["bis"], f.get("kunde"))}


@bericht("rma.gruende", "Rückgabegründe", modul="rma", filter=["von", "bis", "kunde", "artikel"],
         spalten=[Spalte("grund", "Grund"), Spalte("positionen", "Positionen", "zahl", summe=True),
                  Spalte("menge", "Menge", "zahl", summe=True), Spalte("anteil", "Anteil", "prozent"),
                  Spalte("warenwert", "Warenwert", "geld", summe=True)],
         beschreibung="Verteilung der Rückgabegründe über alle Retourenpositionen im Zeitraum")
def gruende(f):
    return {"zeilen": services.gruende(f["von"], f["bis"], f.get("kunde"), f.get("artikel"))}
