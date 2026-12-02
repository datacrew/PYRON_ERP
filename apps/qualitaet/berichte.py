"""Standardberichte Lieferantenqualität (nur lesend)."""
from apps.reporting.registry import Spalte, bericht


@bericht("qualitaet.scorecard", "Lieferanten-Scorecard (Qualität)", modul="qualitaet", filter=["von", "bis", "lieferant"],
         spalten=[Spalte("lieferant", "Lieferant"), Spalte("lieferungen", "Lieferpositionen", "zahl", summe=True),
                  Spalte("termintreue", "Termintreue", "prozent"), Spalte("mengentreue", "Mengentreue", "prozent"),
                  Spalte("qualitaet", "Qualitätsquote", "prozent"), Spalte("preistreue", "Preistreue", "prozent"),
                  Spalte("ppm", "ppm", "zahl"), Spalte("abweichungen", "Abweichungen", "zahl", summe=True),
                  Spalte("punkte", "Punkte", "zahl"), Spalte("klasse", "Klasse"), Spalte("status", "Status")],
         beschreibung="Gewichtete Bewertung aus Termin-, Mengen-, Qualitäts- und Preistreue abzüglich Punkten für "
                      "mittlere/kritische Abweichungen; Klassen A/B/C (Einstellungen ERP_LQ_*)")
def scorecard(f):
    from .bewertung import scorecard as berechnen

    ids = [f["lieferant"].pk] if f.get("lieferant") else None
    zeilen = [{"lieferant": z.lieferant, "lieferungen": z.lieferungen, "termintreue": z.termintreue,
               "mengentreue": z.mengentreue, "qualitaet": z.qualitaet, "preistreue": z.preistreue, "ppm": z.ppm,
               "abweichungen": z.abweichungen, "punkte": z.punkte, "klasse": z.klasse, "status": z.status_anzeige}
              for z in berechnen(f["von"], f["bis"], lieferant_ids=ids)]
    return {"zeilen": zeilen}


@bericht("qualitaet.abweichungen", "Abweichungen nach Lieferant und Art", modul="qualitaet",
         filter=["von", "bis", "lieferant"],
         spalten=[Spalte("lieferant", "Lieferant"), Spalte("art", "Art"), Spalte("anzahl", "Anzahl", "zahl", summe=True),
                  Spalte("offen", "davon offen", "zahl", summe=True), Spalte("kritisch", "davon kritisch", "zahl", summe=True),
                  Spalte("kosten", "Interne Kosten", "geld", summe=True),
                  Spalte("gutschrift", "Gutschrift/Belastung", "geld", summe=True)],
         beschreibung="Nicht stornierte Abweichungen, festgestellt im Zeitraum")
def abweichungen(f):
    from django.db.models import Count, Q, Sum

    from .models import Abweichung

    qs = Abweichung.objects.exclude(status=Abweichung.Status.STORNIERT).filter(
        erkannt_am__gte=f["von"], erkannt_am__lte=f["bis"])
    if f.get("lieferant"):
        qs = qs.filter(lieferant=f["lieferant"])
    arten = dict(Abweichung.Art.choices)
    zeilen = [{"lieferant": z["lieferant__name"], "art": arten.get(z["art"], z["art"]), "anzahl": z["anzahl"],
               "offen": z["offen"], "kritisch": z["kritisch"], "kosten": z["kosten"], "gutschrift": z["gutschrift"]}
              for z in qs.values("lieferant__name", "art").annotate(
                  anzahl=Count("pk"), offen=Count("pk", filter=Q(status__in=Abweichung.OFFENE_STATI)),
                  kritisch=Count("pk", filter=Q(schwere=Abweichung.Schwere.KRITISCH)),
                  kosten=Sum("kosten"), gutschrift=Sum("gutschrift")).order_by("lieferant__name", "art")]
    return {"zeilen": zeilen}
