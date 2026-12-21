"""Hallenmonitor-Widget der Qualifikationen (P6 C2): anonyme Abdeckung je Arbeitsplatz – ohne Namen.

Der Monitor zeigt nur das Nötige: je Pflichtanforderung der Arbeitsplätze der Linie die Anzahl einsetzbarer Personen
gegen die Mindestanzahl. Es werden keine Namen, Nachweise oder Ablaufdaten einzelner Personen angezeigt; deshalb ist
außer dem Recht „hallenmonitor" kein weiteres Modulrecht nötig.
"""
from apps.hallenmonitor.widgets import Parameter, monitor_widget

from . import services


@monitor_widget(
    "qualifikationsabdeckung", "Qualifikationsabdeckung", template="qualifikationen/widgets/abdeckung.html",
    beschreibung="Anonyme Abdeckung der Pflichtqualifikationen und -unterweisungen je Arbeitsplatz der Linie: Anzahl "
                 "einsetzbarer Personen gegen die Mindestanzahl (ohne Namen).",
    icon="bi-mortarboard", module=(),
    parameter=(Parameter("anzahl", "Anzahl Zeilen", standard=6, minimum=1, maximum=30),
               Parameter("nur_probleme", "Nur knappe und unterdeckte Anforderungen", "janein", standard=True)),
)
def qualifikationsabdeckung(k, e):
    zeilen = services.abdeckung(k.arbeitsplatz_ids, k.heute)
    if e["nur_probleme"]:
        zeilen = [z for z in zeilen if z["ampel"] != "ok"]
    rang = {"unterdeckt": 0, "knapp": 1, "ok": 2}
    zeilen.sort(key=lambda z: (rang[z["ampel"]], z["arbeitsplatz"].code))
    return {"zeilen": zeilen[:e["anzahl"]], "weitere": max(0, len(zeilen) - e["anzahl"]),
            "nur_probleme": e["nur_probleme"]}
