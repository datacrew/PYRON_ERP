"""Standardbericht Zoll (nur lesend): Artikelbewertung mit Referenz-Einstandspreis aus Einfuhrkalkulationen."""
from apps.reporting.registry import Spalte, bericht

from . import services


@bericht("zoll.einstandspreise", "Artikelbewertung: Referenz-Einstandspreise (Einfuhr)", modul="einkauf",
         filter=["artikel"],
         spalten=[Spalte("artikelnummer", "Artikel"), Spalte("bezeichnung", "Bezeichnung"),
                  Spalte("warennummer", "Warennummer"), Spalte("ursprungsland", "Ursprung"),
                  Spalte("einkaufspreis", "Stamm-EK", "geld"), Spalte("durchschnittspreis", "Ø-Preis (GLD)", "geld"),
                  Spalte("referenz_einstandspreis", "Ref.-Einstandspreis", "geld"),
                  Spalte("aufschlag", "Aufschlag auf EK", "prozent"), Spalte("kalkulation", "Kalkulation"),
                  Spalte("stichtag", "Stichtag")],
         beschreibung="Jüngste gespeicherte Einfuhr-Referenzkalkulation je Artikel (Zollwert + Fracht + Nebenkosten "
                      "+ Zoll, ohne EUSt) gegen Stamm-Einkaufspreis und gleitenden Durchschnittspreis. "
                      "Referenzwerte, kein Zollbescheid und keine Bewertung im Sinne der Buchführung.")
def einstandspreise(f):
    return {"zeilen": services.einstandspreise(f.get("artikel"))}
