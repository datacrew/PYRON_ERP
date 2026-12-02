"""Standardberichte Anlagen & Investitionen (nur lesend)."""
from apps.reporting.registry import Spalte, bericht


@bericht("anlagen.spiegel", "Anlagenspiegel", modul="anlagen", filter=["bis"],
         spalten=[Spalte("klasse", "Anlagenklasse"), Spalte("anzahl", "Anlagen", "zahl", summe=True),
                  Spalte("ak_anfang", "AK 01.01.", "geld", summe=True), Spalte("zugang", "Zugänge", "geld", summe=True),
                  Spalte("abgang", "Abgänge", "geld", summe=True), Spalte("ak_ende", "AK 31.12.", "geld", summe=True),
                  Spalte("kum_anfang", "Kum. AfA 01.01.", "geld", summe=True),
                  Spalte("afa_jahr", "AfA Geschäftsjahr", "geld", summe=True),
                  Spalte("afa_abgang", "AfA auf Abgänge", "geld", summe=True),
                  Spalte("kum_ende", "Kum. AfA 31.12.", "geld", summe=True),
                  Spalte("bw_anfang", "Buchwert 01.01.", "geld", summe=True),
                  Spalte("bw_ende", "Buchwert 31.12.", "geld", summe=True)],
         beschreibung="Anlagenspiegel (§ 284 Abs. 3 HGB) je Anlagenklasse für das Kalenderjahr des Bis-Datums; "
                      "Grundlage ist die gebuchte AfA")
def spiegel(f):
    from .auswertung import anlagenspiegel

    zeilen, _ = anlagenspiegel(f["bis"].year)
    return {"zeilen": [{**{k: v for k, v in g.items() if k != "klasse"}, "klasse": str(g["klasse"])}
                       for g in zeilen]}


@bericht("anlagen.afa_vorschau", "AfA-Vorschau (fällige Abschreibungen)", modul="anlagen", filter=["stichtag"],
         spalten=[Spalte("inventarnummer", "Inventarnummer"), Spalte("bezeichnung", "Bezeichnung"),
                  Spalte("klasse", "Klasse"), Spalte("methode", "Methode"),
                  Spalte("monate", "Monate", "zahl", summe=True), Spalte("betrag", "AfA", "geld", summe=True),
                  Spalte("buchwert_vorher", "Buchwert vorher", "geld", summe=True),
                  Spalte("buchwert_nachher", "Buchwert nachher", "geld", summe=True)],
         beschreibung="Bis zum Monat des Stichtags fällige, noch nicht gebuchte AfA je aktiver Anlage "
                      "(inkl. Nachholung nicht gebuchter Vormonate)")
def afa_vorschau(f):
    from .services import vorschau

    s = f["stichtag"]
    return {"zeilen": [{"inventarnummer": z.anlage.inventarnummer, "bezeichnung": z.anlage.bezeichnung,
                        "klasse": z.anlage.klasse.code, "methode": z.anlage.methode_kurz, "monate": z.monate,
                        "betrag": z.betrag, "buchwert_vorher": z.buchwert_vorher,
                        "buchwert_nachher": z.buchwert_nachher}
                       for z in vorschau(s.year, s.month)]}


@bericht("anlagen.investitionsplan", "Investitionsplan Plan/Ist", modul="anlagen", filter=["von", "bis"],
         spalten=[Spalte("nummer", "Nummer"), Spalte("jahr", "Planjahr"), Spalte("titel", "Titel"),
                  Spalte("kostenstelle", "Kostenstelle"), Spalte("status", "Status"), Spalte("prioritaet", "Priorität"),
                  Spalte("planbetrag", "Plan", "geld", summe=True), Spalte("ist", "Ist (aktiviert)", "geld", summe=True),
                  Spalte("abweichung", "Abweichung", "geld", summe=True)],
         beschreibung="Investitionen der Planjahre von–bis (ohne verworfene); Ist = Anschaffungskosten der "
                      "daraus aktivierten Anlagen")
def investitionsplan(f):
    from .models import Investition
    from .services import investitionen_mit_ist

    qs = investitionen_mit_ist(Investition.objects.filter(jahr__gte=f["von"].year, jahr__lte=f["bis"].year)
                               .exclude(status=Investition.Status.VERWORFEN)).order_by("jahr", "nummer")
    return {"zeilen": [{"nummer": i.nummer, "jahr": str(i.jahr), "titel": i.titel, "kostenstelle": i.kostenstelle,
                        "status": i.get_status_display(), "prioritaet": i.get_prioritaet_display(),
                        "planbetrag": i.planbetrag, "ist": i.ist, "abweichung": i.ist - i.planbetrag}
                       for i in qs]}
