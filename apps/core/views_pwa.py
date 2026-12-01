"""PWA-Basis (Feature 15): Web-App-Manifest, Service Worker und Offline-Hinweisseite.

Grundsatz (GoBD): Der Service Worker speichert ausschließlich statische Dateien (CSS, JavaScript, Bilder unter
STATIC_URL) zwischen. HTML-Seiten, API-Antworten und alle schreibenden Anfragen (POST, PUT, PATCH, DELETE) laufen
immer direkt zum Server – es gibt kein Offline-Erfassen und keine Warteschlange für spätere Buchungen.
"""
import json

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET

# Bei inhaltlichen Änderungen am Service Worker erhöhen – alte Caches werden dann beim Aktivieren gelöscht.
SW_VERSION = "1"


def _app_name():
    from .context_processors import mandant_kopfzeile

    try:
        name = mandant_kopfzeile().name
    except Exception:  # noqa: BLE001 – z. B. vor der ersten Migration
        name = ""
    return f"PYRON ERP · {name}" if name else "PYRON ERP"


@require_GET
def manifest(request):
    """Web-App-Manifest; Icon-Pfade über ``static()``, damit sie auch mit gehashten Dateinamen (WhiteNoise) stimmen."""
    daten = {
        "name": _app_name(),
        "short_name": "PYRON ERP",
        "description": "ERP für den Mittelstand – Produktion, Lager, Versand, Freigaben",
        "lang": "de",
        "dir": "ltr",
        "start_url": reverse("core:dashboard") + "?quelle=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#f4f6f9",
        "theme_color": "#212529",
        "icons": [
            {"src": static("pwa/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("pwa/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("pwa/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Scannen", "url": reverse("core:suche") + "?scan=1"},
            {"name": "Freigaben", "url": reverse("core:freigaben")},
        ],
    }
    antwort = JsonResponse(daten, json_dumps_params={"ensure_ascii": False})
    antwort["Content-Type"] = "application/manifest+json; charset=utf-8"
    antwort["Cache-Control"] = "public, max-age=3600"
    return antwort


SW_QUELLTEXT = """/* PYRON ERP – Service Worker (Feature 15). Nur statische Dateien werden zwischengespeichert,
   niemals Seiten mit Daten und niemals schreibende Anfragen (GoBD: kein Offline-Erfassen). */
"use strict";
const CACHE = "pyron-statisch-v%(version)s";
const STATIC_PREFIX = %(static_url)s;
const OFFLINE_URL = %(offline_url)s;
const VORAB = [OFFLINE_URL, %(vorab)s];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(VORAB)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((namen) => Promise.all(
    namen.filter((n) => n.startsWith("pyron-") && n !== CACHE).map((n) => caches.delete(n))
  )).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;                       // Schreiben geht immer direkt zum Server
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith(STATIC_PREFIX)) {
    // Statische Dateien: sofort aus dem Cache, im Hintergrund aktualisieren
    e.respondWith(caches.open(CACHE).then((c) => c.match(req).then((treffer) => {
      const netz = fetch(req).then((antwort) => {
        if (antwort.ok) c.put(req, antwort.clone());
        return antwort;
      }).catch(() => treffer);
      return treffer || netz;
    })));
    return;
  }
  if (req.mode === "navigate") {
    // Seiten immer vom Server; nur ohne Verbindung erscheint der Offline-Hinweis (keine gespeicherten Daten)
    e.respondWith(fetch(req).catch(() => caches.match(OFFLINE_URL)));
  }
});
"""


@require_GET
def service_worker(request):
    """Service Worker unter ``/sw.js`` (Geltungsbereich der ganzen Anwendung)."""
    vorab = [static(p) for p in ("css/erp-mobil.css", "js/erp-mobil.js", "js/erp-scan.js", "pwa/icon-192.png")]
    js = SW_QUELLTEXT % {
        "version": SW_VERSION,
        "static_url": json.dumps(settings.STATIC_URL if settings.STATIC_URL.startswith("/") else "/" + settings.STATIC_URL),
        "offline_url": json.dumps(reverse("core:offline")),
        "vorab": ", ".join(json.dumps(v) for v in vorab),
    }
    antwort = HttpResponse(js, content_type="application/javascript; charset=utf-8")
    antwort["Service-Worker-Allowed"] = "/"
    antwort["Cache-Control"] = "no-cache"
    return antwort


@require_GET
def offline(request):
    """Hinweisseite ohne Verbindung – eigenständig (ohne CDN, ohne Benutzerdaten), damit sie gefahrlos im Cache liegt."""
    antwort = render(request, "core/offline.html")
    antwort["Cache-Control"] = "no-cache"
    return antwort
