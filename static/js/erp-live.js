/* Live-Signale per WebSocket mit automatischem Rückfall auf Abruf (UI-Modernisierung, Punkt 2)
 *
 * - Verbindet sich mit <html data-live="/ws/live/"> (nur angemeldet). Fehlt der optionale WebSocket-Prozess,
 *   schlägt die Verbindung fehl; die Seite arbeitet dann wie bisher mit regelmäßigem Abruf weiter und versucht
 *   es mit wachsendem Abstand (bis 5 min) erneut.
 * - Empfangene Signale werden als DOM-Ereignis „erp:live" (detail = {typ, …}) verteilt; „erp:live-status"
 *   meldet Verbindung auf/zu. Nach jedem (Wieder-)Verbinden kommt {typ: "verbunden"}, damit Seiten verpasste
 *   Änderungen nachladen.
 * - Benachrichtigungsglocke: Zähler sofort bei Signal, sonst alle 60 s (nur sichtbarer Tab) nachladen.
 */
(function () {
  "use strict";
  var ERP = window.ERP = window.ERP || {};
  var pfad = document.documentElement.getAttribute("data-live");
  var live = ERP.live = {verbunden: false, aktiv: !!(pfad && "WebSocket" in window)};

  function melden(name, detail) { document.dispatchEvent(new CustomEvent(name, {detail: detail})); }

  // ---------------------------------------------------------------- Verbindung
  var versuch = 0, ws = null, timer = null;
  function planen() {
    clearTimeout(timer);
    versuch += 1;
    var sek = Math.min(300, Math.pow(2, Math.min(versuch, 9)));
    timer = setTimeout(verbinden, sek * 1000 * (0.75 + Math.random() * 0.5));
  }
  function verbinden() {
    if (!live.aktiv || ws) return;
    if (document.hidden) { document.addEventListener("visibilitychange", verbinden, {once: true}); return; }
    var offen = false;
    try {
      ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + pfad);
    } catch (e) { ws = null; planen(); return; }
    ws.onopen = function () {
      offen = true; versuch = 0; live.verbunden = true;
      melden("erp:live-status", {verbunden: true});
      melden("erp:live", {typ: "verbunden"});
    };
    ws.onmessage = function (ev) {
      var d;
      try { d = JSON.parse(ev.data); } catch (e) { return; }
      if (!d || !d.typ || d.typ === "ping" || d.typ === "hallo") return;
      melden("erp:live", d);
    };
    ws.onclose = function (ev) {
      ws = null;
      if (offen) { live.verbunden = false; melden("erp:live-status", {verbunden: false}); }
      if (ev.code === 4401 || ev.code === 4403) versuch = Math.max(versuch, 8);  // abgemeldet/abgelehnt: selten erneut
      planen();
    };
  }
  window.addEventListener("pagehide", function () { if (ws) { try { ws.close(1000); } catch (e) { /* egal */ } } });
  if (live.aktiv) verbinden();

  /* Hilfsfunktion für Seiten: fn bei Signal `typ` aufrufen (gebündelt, höchstens alle `abstand` ms),
   * zusätzlich nach Wiederverbindung. */
  ERP.live.bei = function (typ, fn, abstand) {
    var warte = null, zuletzt = 0;
    abstand = abstand || 1500;
    document.addEventListener("erp:live", function (ev) {
      var d = ev.detail || {};
      if (d.typ !== typ && d.typ !== "verbunden") return;
      if (warte) return;
      var verzug = Math.max(150, zuletzt + abstand - Date.now());
      warte = setTimeout(function () { warte = null; zuletzt = Date.now(); fn(d); }, verzug);
    });
  };

  // ---------------------------------------------------------------- Benachrichtigungsglocke
  var glocke = document.getElementById("bn-glocke");
  if (glocke && window.fetch) {
    var letzte = null;
    var aktualisieren = function () {
      return fetch(glocke.dataset.url, {credentials: "same-origin", headers: {"Accept": "application/json"}})
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          var n = d.ungelesen || 0, b = document.getElementById("bn-anzahl");
          b.textContent = n > 99 ? "99+" : n;
          b.classList.toggle("d-none", !n);
          glocke.title = n ? n + " ungelesene Benachrichtigung(en)" : "Benachrichtigungen";
          if (letzte !== null && n > letzte) melden("erp:benachrichtigungen-neu", {ungelesen: n, neu: n - letzte});
          letzte = n;
        })
        .catch(function () {});
    };
    ERP.glockeAktualisieren = aktualisieren;
    aktualisieren();
    ERP.live.bei("benachrichtigung", aktualisieren, 2000);
    document.addEventListener("erp:bereich-ersetzt", function () { aktualisieren(); });
    // Rückfall ohne WebSocket: alle 60 s, nur wenn der Tab sichtbar ist
    setInterval(function () { if (!live.verbunden && !document.hidden) aktualisieren(); }, 60000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden && !live.verbunden) aktualisieren(); });
  }
})();
