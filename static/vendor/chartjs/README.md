# Chart.js (lokal ausgeliefert)

- **Paket:** Chart.js
- **Version:** 4.4.4 (UMD-Build `dist/chart.umd.min.js`)
- **Quelle:** https://www.chartjs.org/ – bezogen über npm/jsDelivr (`chart.js@4.4.4`)
- **Lizenz:** MIT, Copyright (c) 2014-2024 Chart.js Contributors – siehe `LICENSE.md`
- **SHA-256:** `b38076762f7363bc9e912b68b8e034826798db5df26bb61f000ec2e7a3137bc7`

Chart.js wird bewusst lokal aus `static/` ausgeliefert (Agenda Abschnitt 3, Punkt 4):
keine Abhängigkeit von externen CDNs, Offline-Betrieb im Firmennetz und keine
Übermittlung von IP-Adressen an Dritte (Datenschutz).

Einbindung in Templates:

```django
{% load static %}
<script src="{% static 'vendor/chartjs/chart.umd.min.js' %}"></script>
```

Aktualisierung: neue Version herunterladen, Datei ersetzen, Version und Prüfsumme
hier anpassen, danach `python manage.py collectstatic --noinput` auf dem Server.
