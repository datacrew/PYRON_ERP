"""Dashboard-Widget „Benachrichtigungen“: die dringendsten offenen Hinweise des Benutzers (benutzerbezogen → nie
gecacht). Liest nur den gespeicherten Stand – der Abgleich läuft beim Öffnen der Zentrale bzw. per Zeitplan."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import widget


@widget(code="benachrichtigungen", titel="Benachrichtigungen", modul="benachrichtigungen", typ="liste",
        groesse="mittel", icon="bi-bell", live=True, link="benachrichtigungen:index",
        template="benachrichtigungen/widgets/benachrichtigungen.html",
        beschreibung="Ihre offenen Hinweise zu Fehlteilen, Freigaben, Wartungen, Qualifikationen, Vertragsfristen "
                     "und Schichtbuch – dringende zuerst, Ihnen zugewiesene markiert.")
def benachrichtigungen(k):
    from django.db.models import Count, Q

    from .models import Benachrichtigung, Stufe

    offen = Benachrichtigung.objects.filter(empfaenger_id=k.user.pk, erledigt_am__isnull=True)
    z = offen.aggregate(n=Count("pk"), ungelesen=Count("pk", filter=Q(gelesen_am__isnull=True)),
                        dringend=Count("pk", filter=Q(stufe=Stufe.DANGER)))
    liste = sorted(offen.order_by("-erstmals_am")[:50], key=lambda b: (b.stufe_rang, b.faellig_am is None,
                                                                       b.faellig_am or b.erstmals_am.date()))[:5]
    zeilen = [{"titel": b.titel, "text": b.text, "stufe": b.stufe, "faellig": b.faellig_am, "mir": b.mir_zugewiesen,
               "gelesen": bool(b.gelesen_am), "url": _url("benachrichtigungen:oeffnen", b.pk)} for b in liste]
    return {"offen": z["n"], "ungelesen": z["ungelesen"], "dringend": z["dringend"], "zeilen": zeilen,
            "liste_url": _url("benachrichtigungen:index")}
