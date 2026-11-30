---
titel: Verwaltung: Benutzer, Profile und Einstellungen
bereich: Verwaltung
modul: verwaltung
seiten: core:verwaltung, core:benutzer*, core:rolle*, core:ldap*, core:dashboard_standard*, core:module, core:mandant, core:audit, core:nummernkreis*
stichworte: Benutzer, Rolle, Profil, Gruppe, Rechte, LDAP, Active Directory, Module, Firma, Mandant, Audit, Protokoll, Nummernkreis, Einführung zurücksetzen
reihenfolge: 95
---
Die Verwaltung ist Administratoren vorbehalten.

## Benutzer und Berechtigungsprofile
- [Benutzer](url:core:benutzer_liste) anlegen, sperren und einem oder mehreren **Profilen** zuordnen. Die wirksamen Rechte ergeben sich aus allen Profilen plus direkten Rechten.
- [Profile](url:core:rollen_liste) bündeln Modulrechte (Lesen, Anlegen, Ändern, Löschen, Freigeben). Mitgelieferte Standardprofile decken typische Rollen ab.
- In der Benutzerbearbeitung sehen Sie den Stand der **Einführung** und können sie mit **Einführung zurücksetzen** neu starten lassen.

## Anmeldung über LDAP/Active Directory
Unter [LDAP](url:core:ldap) ordnen Sie AD-Gruppen den Profilen zu. Die Zuordnung wird bei jeder Anmeldung abgeglichen.

## Weitere Einstellungen
- [Module](url:core:module): nicht genutzte Module abschalten – sie verschwinden für alle Benutzer.
- [Firma](url:core:mandant): Stammdaten des Unternehmens für Belege.
- [Nummernkreise](url:core:nummernkreis_liste): Präfix und Stellen; der Zählerstand ist zur Lückenlosigkeit gesperrt.
- [Standard-Dashboards](url:core:dashboard_standards) je Profil.
- [Audit-Protokoll](url:core:audit): wer hat wann was geändert.
