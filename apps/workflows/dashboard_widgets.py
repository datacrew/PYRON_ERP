"""Dashboard-Widget „Meine Freigaben“: offene Freigabestufen des Benutzers (benutzerbezogen → nie gecacht).

Ohne Modulrecht sichtbar (``modul=""``), weil der Inhalt selbst nach Zuständigkeit gefiltert ist – Genehmiger
brauchen kein Recht im Modul „Workflows“.
"""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import widget


@widget(code="meine_freigaben", titel="Meine Freigaben", modul="", typ="liste", groesse="mittel",
        icon="bi-diagram-3", live=True, link="workflows:index", template="workflows/widgets/meine_freigaben.html",
        beschreibung="Freigabestufen (Bestellungen, Eingangsrechnungen, DMS-Rechnungen, Investitionen), die auf Ihre "
                     "Entscheidung warten – direkt, als Vertretung oder nach Eskalation; überfällige zuerst.")
def meine_freigaben(k):
    from django.utils import timezone

    from . import services
    from .models import Workflowinstanz

    qs = services.meine_aufgaben(k.user)
    jetzt = timezone.now()
    zeilen = [{"nummer": s.instanz.nummer, "text": s.instanz.objekt_text, "stufe": s.name, "betrag": s.instanz.betrag,
               "ueberfaellig": bool(s.faellig_am and s.faellig_am < jetzt), "url": _url("workflows:vorgang", s.instanz_id)}
              for s in qs[:5]]
    anzahl = qs.count() if len(zeilen) == 5 else len(zeilen)
    eigene = Workflowinstanz.objects.filter(gestartet_von_id=k.user.pk, status=Workflowinstanz.Status.LAEUFT).count()
    return {"anzahl": anzahl, "zeilen": zeilen, "eigene": eigene, "ueberfaellig": sum(z["ueberfaellig"] for z in zeilen),
            "liste_url": _url("workflows:index")}
