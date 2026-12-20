---
titel: Schichtübergabebuch – offene Punkte an die Folgeschicht übergeben
bereich: Produktion
modul: schichtbuch
seiten: schichtbuch:*
stichworte: Schichtbuch, Schichtübergabebuch, Schichtübergabe, Übergabe, Übernahme, Folgeschicht, Schicht, Frühschicht, Spätschicht, Nachtschicht, Störung, Material, Qualität, offene Aufgabe, Information, Zuständig, Zuständigkeit, Status, Lesebestätigung, gelesen, Korrektur, Version, Freigabe, Entwurf, Produktionslinie, Arbeitsplatz, Fertigungsauftrag, Wartungsauftrag, Störmeldung, GoBD
reihenfolge: 41
---
Im **Schichtübergabebuch** halten Sie fest, was die nächste Schicht wissen muss: Störungen, fehlendes Material, Qualitätsthemen, offene Aufgaben und allgemeine Informationen. Am Schichtende fassen Sie alle offenen und alle in der Schicht erledigten Punkte zu einer **Übergabe** zusammen. Die Folgeschicht bestätigt die Übernahme.

Sie finden das Modul im Menü unter **[Schichtübergabebuch](url:schichtbuch:index)**.

## Einen Punkt erfassen

1. Klicken Sie auf **+ Eintrag**.
2. Wählen Sie die **Kategorie**: *Störung*, *Material*, *Qualität*, *Offene Aufgabe* oder *Information*.
3. Geben Sie **Titel** und **Beschreibung** ein. Schichtdatum und Schicht sind mit der aktuellen Schicht vorbelegt.
4. Ordnen Sie den Punkt optional einer **Produktionslinie** und/oder einem **Arbeitsplatz** zu. Der Arbeitsplatz muss zur gewählten Linie gehören. Ohne Linie und Arbeitsplatz gilt der Punkt für die ganze Schicht.
5. Verknüpfen Sie bei Bedarf einen **Fertigungsauftrag**, einen **Wartungsauftrag** oder eine **Störmeldung**.
6. Wählen Sie optional eine **zuständige Person** und setzen Sie **Lesebestätigung anfordern**, wenn die Kenntnisnahme dokumentiert werden soll.
7. **Als Entwurf speichern** oder direkt **Speichern und freigeben**.

Einen **Entwurf** sehen nur Sie selbst. Sie finden ihn auf der Übersicht unter Ihren Entwürfen und können ihn ändern, löschen oder später freigeben. Erst mit der **Freigabe** erhält der Punkt eine Nummer (z. B. `SB-2026-00012`) und wird für andere sichtbar.

Punkte der Kategorie *Information* gelten mit der Freigabe als erledigt. Sie erscheinen einmal als „neu“ in der nächsten Übergabe.

## Freigegebene Punkte sind unveränderlich

Nach der Freigabe kann der Inhalt eines Punktes nicht mehr geändert oder gelöscht werden. Das schützt die Nachvollziehbarkeit (GoBD-analog).

- **Korrigieren:** Auf der Detailseite legt **Korrektur anlegen** eine neue Version als Entwurf an. Ändern Sie den Inhalt, geben Sie einen **Korrekturgrund** an und geben Sie die Version frei. Die neue Version verweist auf ihre Vorgängerin. Alle Versionen bleiben auf der Detailseite sichtbar.
- Eine angeforderte Lesebestätigung ist nach einer Korrektur erneut nötig, weil sich der Inhalt geändert hat.

## Status, Zuständigkeit und Kommentare

Im Bereich **Bearbeiten** auf der Detailseite ändern Sie:

- den **Bearbeitungsstatus**: *Offen*, *In Bearbeitung*, *Erledigt*,
- die **Zuständigkeit** (auch „niemand“),
- oder schreiben einen **Kommentar**.

Jede Änderung steht mit Zeitpunkt, Benutzer, altem und neuem Wert im **Verlauf** des Punktes. Der Verlauf kann nicht geändert werden.

## Lesebestätigung

Ist eine Lesebestätigung angefordert, erscheint auf der Detailseite die Schaltfläche **Gelesen bestätigen**. Die Übersicht zeigt oben, wie viele angeforderte Bestätigungen Ihnen noch fehlen, und verlinkt diese Punkte. Wer wann gelesen hat, steht auf der Detailseite.

## Schichtübergabe

1. Öffnen Sie **[Übergaben](url:schichtbuch:uebergaben)** und klicken Sie auf **+ Übergabe**.
2. Wählen Sie Schichtdatum, übergebende Schicht und die **Produktionslinie**. Ohne Linie entsteht eine linienübergreifende Übergabe mit allen Punkten. Optional schreiben Sie eine Bemerkung zur Übergabe.
3. Die Seite zeigt eine **Vorschau**:
   - **Offen – an Folgeschicht:** alle noch nicht erledigten Punkte der Linie,
   - **In der Schicht erledigt:** Punkte, die seit der letzten Übergabe derselben Linie erledigt wurden (bei der ersten Übergabe: seit Schichtbeginn),
   - Punkte, die in dieser Schicht neu hinzugekommen sind, sind als **neu** markiert.
4. Mit **Punkt ergänzen** erfassen Sie noch fehlende Punkte direkt für diese Linie. Klicken Sie auf **Übergabe abschließen**.

Beim Abschließen werden die Punkte mit ihrem Stand (Version, Status, Zuständigkeit) festgeschrieben. Die Übergabe erhält eine Nummer (z. B. `SU-2026-00003`) und kann danach nicht mehr geändert oder gelöscht werden. Die **Folgeschicht** wird automatisch bestimmt: die nächste aktive Schicht, nach der Nachtschicht die Frühschicht des Folgetags.

Die Folgeschicht öffnet die Übergabe und klickt auf **Übernahme bestätigen**. Wer wann übernommen hat, steht auf der Übergabe.

## Wer sieht was?

- Die **Schichtleitung** (Recht *Freigeben*) sieht alle Linien.
- Alle anderen sehen die Punkte und Übergaben **ihrer Linien**, Punkte ohne Linie, linienübergreifende Übergaben sowie Punkte, die sie selbst angelegt haben oder für die sie zuständig sind. Welche Linien zu einem Benutzer gehören, pflegt die Schichtleitung unter **Linienzuordnungen**. Ein Punkt gehört auch dann zu einer Linie, wenn nur ein Arbeitsplatz dieser Linie gewählt ist.
- Enthält eine Übergabe Punkte, die Sie nicht sehen dürfen, werden diese ausgeblendet. Ein Hinweis nennt ihre Anzahl.

## Schichten und Linienzuordnungen

Die Schichtleitung pflegt unter **Schichten** die Schichtzeiten. Voreingestellt sind Früh (06–14 Uhr), Spät (14–22 Uhr) und Nacht (22–06 Uhr). Die **Reihenfolge** bestimmt die Folgeschicht. Ein Ende vor dem Beginn bedeutet, dass die Schicht am Folgetag endet.

Die Produktionslinien selbst werden im Modul **[Produktions-Dashboards](hilfe:hallenmonitor)** angelegt.

## Datenschutz

Das Schichtübergabebuch speichert Namen nur dort, wo sie für die Nachvollziehbarkeit nötig sind: Ersteller, Zuständige, Lesebestätigungen, Übernahmen. Es gibt **keine Auswertungen je Person**, also keine Zählungen, Dauern oder Ranglisten.

## Rechte

| Recht *Schichtübergabebuch* | erlaubt |
|---|---|
| **Lesen** | Übersicht, Punkte und Übergaben der eigenen Linien ansehen, Lesebestätigung und Übernahme |
| **Anlegen** | Punkte erfassen und freigeben, Übergaben anlegen und abschließen |
| **Ändern** | Korrekturen anlegen, Status, Zuständigkeit und Kommentare |
| **Freigeben** | Schichtleitung: alle Linien sehen, Schichten und Linienzuordnungen pflegen |
| **Löschen** | Entwürfe anderer Benutzer und nicht abgeschlossene Übergaben löschen |
