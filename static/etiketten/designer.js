/* PYRON ERP – Etiketten-Designer (P5 / A2). Vanilla-JS ohne Fremdbibliotheken und ohne CDN (offlinefähig).
 *
 * WYSIWYG: Das Etikett wird vom Server exakt so als SVG gerendert, wie es gedruckt wird (gleicher Renderer wie PDF);
 * darüber liegen verschiebbare Rahmen je Element (Drag & Drop per Pointer-Events → Maus, Stift und Touch).
 * Koordinaten in mm, Raster 0,5 mm. Speichern legt serverseitig eine neue, unveränderliche Version an.
 */
(function () {
  "use strict";
  var wurzel = document.getElementById("etikett-designer");
  if (!wurzel) { return; }
  var konfig = JSON.parse(document.getElementById("etikett-konfig").textContent);
  var inhalt = JSON.parse(document.getElementById("etikett-inhalt").textContent) || {};
  var elemente = Array.isArray(inhalt.elemente) ? inhalt.elemente : [];
  var csrf = wurzel.getAttribute("data-csrf");
  var buehne = wurzel.querySelector(".ed-buehne");
  var bild = wurzel.querySelector(".ed-bild");
  var ebenen = wurzel.querySelector(".ed-ebenen");
  var panel = wurzel.querySelector(".ed-eigenschaften");
  var hinweisBox = wurzel.querySelector(".ed-hinweise");
  var statusBox = wurzel.querySelector(".ed-status");
  var RASTER = 0.5;
  var zoom = 4, auswahl = null, geaendert = false, vorschauTimer = null, vorschauNr = 0;

  var FELDER = {
    text: [["text", "Text (Variablen in {…})", "textarea"], ["groesse", "Schriftgröße (pt)", "zahl", 3, 200, 0.5],
      ["fett", "Fett", "bool"], ["ausrichtung", "Ausrichtung", "auswahl", { links: "links", mitte: "mittig", rechts: "rechts" }],
      ["drehung", "Drehung", "auswahl", { 0: "0°", 90: "90°", 180: "180°", 270: "270°" }]],
    barcode: [["symbologie", "Barcode-Typ", "auswahl", konfig.symbologien], ["wert", "Inhalt (Variablen in {…})", "text"],
      ["klartext", "Klartext unter dem Strichcode", "bool"],
      ["drehung", "Drehung", "auswahl", { 0: "0°", 90: "90°", 180: "180°", 270: "270°" }]],
    linie: [["staerke", "Strichstärke (mm)", "zahl", 0.05, 10, 0.05]],
    rahmen: [["staerke", "Strichstärke (mm)", "zahl", 0.05, 10, 0.05], ["radius", "Eckenradius (mm)", "zahl", 0, 50, 0.5]],
    bild: [["drehung", "Drehung", "auswahl", { 0: "0°", 90: "90°", 180: "180°", 270: "270°" }]]
  };
  var NAMEN = { text: "Text", barcode: "Barcode", linie: "Linie", rahmen: "Rahmen", bild: "Logo/Bild" };

  function runden(v) { return Math.round(v / RASTER) * RASTER; }
  function begrenzen(v, min, max) { return Math.min(Math.max(v, min), max); }
  function finden(id) { for (var i = 0; i < elemente.length; i++) { if (elemente[i].id === id) { return elemente[i]; } } return null; }
  function neueId() {
    var n = 0;
    elemente.forEach(function (e) { var m = /^e(\d+)$/.exec(e.id || ""); if (m) { n = Math.max(n, +m[1]); } });
    return "e" + (n + 1);
  }
  function geaendertSetzen() { geaendert = true; statusBox.textContent = "Ungespeicherte Änderungen"; statusBox.className = "ed-status small mt-2 text-warning"; }

  /* ------------------------------------------------------------ Darstellung */
  function zoomAnpassen() {
    var verfuegbar = buehne.parentNode.clientWidth - 16;
    zoom = begrenzen(verfuegbar / konfig.breite, 1.5, 8);
  }
  function zeichnen() {
    buehne.style.width = (konfig.breite * zoom) + "px";
    buehne.style.height = (konfig.hoehe * zoom) + "px";
    ebenen.innerHTML = "";
    elemente.forEach(function (e) {
      var d = document.createElement("div");
      d.className = "ed-element ed-" + e.typ + (e.id === auswahl ? " ed-gewaehlt" : "");
      d.setAttribute("data-id", e.id);
      d.title = NAMEN[e.typ] + (e.text ? ": " + e.text : e.wert ? ": " + e.wert : "");
      var h = Math.max((+e.h || 0) * zoom, 8), b = Math.max((+e.b || 0) * zoom, 8);
      d.style.left = (+e.x * zoom) + "px";
      d.style.top = ((+e.y * zoom) - (e.typ === "linie" && !(+e.h) ? 4 : 0)) + "px";
      d.style.width = b + "px";
      d.style.height = h + "px";
      if (e.id === auswahl) {
        var g = document.createElement("span");
        g.className = "ed-griff";
        g.setAttribute("aria-hidden", "true");
        d.appendChild(g);
      }
      ebenen.appendChild(d);
    });
  }
  function vorschauPlanen() {
    clearTimeout(vorschauTimer);
    vorschauTimer = setTimeout(vorschauLaden, 250);
  }
  function anfrage(url, daten) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest" },
      body: JSON.stringify(daten)
    }).then(function (r) { return r.json().then(function (j) { j._status = r.status; return j; }); });
  }
  function vorschauLaden() {
    var nr = ++vorschauNr;
    anfrage(konfig.url_vorschau, { inhalt: { schema: 1, elemente: elemente } }).then(function (j) {
      if (nr !== vorschauNr) { return; }
      if (j.fehler) { hinweisBox.textContent = j.fehler; return; }
      bild.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(j.svg);
      hinweisBox.textContent = (j.hinweise || []).join(" · ");
    }).catch(function () { hinweisBox.textContent = "Vorschau konnte nicht geladen werden."; });
  }
  function aktualisieren(ohnePanel) {
    zeichnen();
    if (!ohnePanel) { panelZeichnen(); }
    vorschauPlanen();
  }

  /* ------------------------------------------------------------ Eigenschaften */
  function feld(e, def) {
    var name = def[0], art = def[2], w = document.createElement("div");
    w.className = "mb-2";
    var id = "ed-f-" + name, eingabe;
    if (art === "bool") {
      w.className = "form-check mb-2";
      eingabe = document.createElement("input");
      eingabe.type = "checkbox"; eingabe.className = "form-check-input"; eingabe.checked = !!e[name];
      var l = document.createElement("label"); l.className = "form-check-label"; l.htmlFor = id; l.textContent = def[1];
      eingabe.id = id; w.appendChild(eingabe); w.appendChild(l);
    } else {
      var lab = document.createElement("label"); lab.className = "form-label small mb-1"; lab.htmlFor = id; lab.textContent = def[1];
      w.appendChild(lab);
      if (art === "auswahl") {
        eingabe = document.createElement("select"); eingabe.className = "form-select form-select-sm";
        Object.keys(def[3]).forEach(function (k) {
          var o = document.createElement("option"); o.value = k; o.textContent = def[3][k];
          if (String(e[name]) === k) { o.selected = true; }
          eingabe.appendChild(o);
        });
      } else if (art === "textarea") {
        eingabe = document.createElement("textarea"); eingabe.rows = 2; eingabe.className = "form-control form-control-sm";
        eingabe.value = e[name] || "";
      } else {
        eingabe = document.createElement("input"); eingabe.className = "form-control form-control-sm";
        if (art === "zahl") { eingabe.type = "number"; eingabe.min = def[3]; eingabe.max = def[4]; eingabe.step = def[5]; eingabe.inputMode = "decimal"; }
        else { eingabe.type = "text"; }
        eingabe.value = e[name] === undefined ? "" : e[name];
      }
      eingabe.id = id; w.appendChild(eingabe);
    }
    eingabe.addEventListener(art === "text" || art === "textarea" || art === "zahl" ? "input" : "change", function () {
      var wert = art === "bool" ? eingabe.checked : art === "zahl" ? parseFloat(eingabe.value) : eingabe.value;
      if (art === "zahl" && isNaN(wert)) { return; }
      if (name === "drehung") { wert = parseInt(wert, 10); }
      e[name] = wert;
      if (name === "symbologie" && (wert === "qr" || wert === "datamatrix")) { e.h = e.b = Math.min(e.b, e.h); }
      geaendertSetzen();
      aktualisieren(name !== "symbologie");
    });
    return w;
  }
  function panelZeichnen() {
    panel.innerHTML = "";
    var e = finden(auswahl);
    if (!e) { panel.innerHTML = '<p class="text-muted mb-0">Element anklicken, um es zu bearbeiten.</p>'; return; }
    var kopf = document.createElement("div"); kopf.className = "fw-semibold mb-2"; kopf.textContent = NAMEN[e.typ] + " (" + e.id + ")";
    panel.appendChild(kopf);
    var reihe = document.createElement("div"); reihe.className = "row g-2";
    [["x", "X (mm)"], ["y", "Y (mm)"], ["b", "Breite (mm)"], ["h", "Höhe (mm)"]].forEach(function (p) {
      var c = document.createElement("div"); c.className = "col-6";
      c.appendChild(feld(e, [p[0], p[1], "zahl", 0, 1000, RASTER])); reihe.appendChild(c);
    });
    panel.appendChild(reihe);
    (FELDER[e.typ] || []).forEach(function (def) { panel.appendChild(feld(e, def)); });
  }

  /* ------------------------------------------------------------ Neue Elemente */
  function hinzufuegen(e) {
    e.id = neueId();
    e.x = e.x === undefined ? 2 : e.x; e.y = e.y === undefined ? 2 : e.y;
    elemente.push(e);
    auswahl = e.id;
    geaendertSetzen();
    aktualisieren();
  }
  function hatVariable(n) { return Object.prototype.hasOwnProperty.call(konfig.variablen, n); }
  function erstesVar(liste, ersatz) {
    for (var i = 0; i < liste.length; i++) { if (hatVariable(liste[i])) { return "{" + liste[i] + "}"; } }
    return ersatz;
  }
  wurzel.querySelectorAll("[data-neu]").forEach(function (el) {
    var typ = el.getAttribute("data-neu");
    if (typ === "text") {
      el.addEventListener("click", function () { hinzufuegen({ typ: "text", b: Math.min(40, konfig.breite - 4), h: 6, text: "Text", groesse: 10, fett: false, ausrichtung: "links", drehung: 0 }); });
    } else if (typ === "linie") {
      el.addEventListener("click", function () { hinzufuegen({ typ: "linie", b: Math.min(40, konfig.breite - 4), h: 0, staerke: 0.3 }); });
    } else if (typ === "rahmen") {
      el.addEventListener("click", function () { hinzufuegen({ typ: "rahmen", x: 0.5, y: 0.5, b: konfig.breite - 1, h: konfig.hoehe - 1, staerke: 0.3, radius: 0 }); });
    } else if (typ === "variable") {
      el.addEventListener("change", function () {
        if (!el.value) { return; }
        var e = finden(auswahl), v = "{" + el.value + "}";
        if (e && e.typ === "text") { e.text = (e.text ? e.text + " " : "") + v; geaendertSetzen(); aktualisieren(); }
        else if (e && e.typ === "barcode") { e.wert = v; geaendertSetzen(); aktualisieren(); }
        else { hinzufuegen({ typ: "text", b: Math.min(50, konfig.breite - 4), h: 6, text: v, groesse: 10, fett: false, ausrichtung: "links", drehung: 0 }); }
        el.value = "";
      });
    } else if (typ === "barcode") {
      el.addEventListener("change", function () {
        var s = el.value;
        if (!s) { return; }
        var quadrat = s === "qr" || s === "datamatrix";
        var kante = Math.min(20, konfig.hoehe - 4, konfig.breite - 4);
        var wert = s === "ean13" ? erstesVar(["ean"], "400638133393")
          : erstesVar(["artikelnummer", "charge", "lagerplatz", "seriennummer", "lieferschein"], "123456");
        hinzufuegen({ typ: "barcode", symbologie: s, wert: wert, klartext: !quadrat, drehung: 0,
          b: quadrat ? kante : Math.min(50, konfig.breite - 4), h: quadrat ? kante : Math.min(15, konfig.hoehe - 4) });
        el.value = "";
      });
    } else if (typ === "bild") {
      el.addEventListener("change", function () {
        var datei = el.files && el.files[0];
        el.value = "";
        if (!datei) { return; }
        if (datei.size > konfig.max_bild) { hinweisBox.textContent = "Bild zu groß (höchstens " + Math.round(konfig.max_bild / 1024) + " KB)."; return; }
        var leser = new FileReader();
        leser.onload = function () { hinzufuegen({ typ: "bild", b: Math.min(20, konfig.breite - 4), h: Math.min(15, konfig.hoehe - 4), drehung: 0, src: leser.result }); };
        leser.readAsDataURL(datei);
      });
    }
  });

  /* ------------------------------------------------------------ Drag & Drop (Pointer-Events) */
  var zug = null;
  ebenen.addEventListener("pointerdown", function (ev) {
    var d = ev.target.closest(".ed-element");
    if (!d) { return; }
    ev.preventDefault();
    var e = finden(d.getAttribute("data-id"));
    if (auswahl !== e.id) { auswahl = e.id; zeichnen(); panelZeichnen(); d = ebenen.querySelector('[data-id="' + e.id + '"]'); }
    zug = { e: e, griff: ev.target.classList.contains("ed-griff"), sx: ev.clientX, sy: ev.clientY,
      x: +e.x, y: +e.y, b: +e.b, h: +e.h, bewegt: false };
    try { ebenen.setPointerCapture(ev.pointerId); } catch (x) { /* ältere Browser */ }
    buehne.focus({ preventScroll: true });
  });
  ebenen.addEventListener("pointermove", function (ev) {
    if (!zug) { return; }
    var dx = (ev.clientX - zug.sx) / zoom, dy = (ev.clientY - zug.sy) / zoom, e = zug.e;
    if (Math.abs(dx) + Math.abs(dy) > 0.2) { zug.bewegt = true; }
    if (zug.griff) {
      e.b = begrenzen(runden(zug.b + dx), e.typ === "linie" ? 0 : 1, konfig.breite - e.x);
      e.h = begrenzen(runden(zug.h + dy), e.typ === "linie" ? 0 : 1, konfig.hoehe - e.y);
      if (e.typ === "barcode" && (e.symbologie === "qr" || e.symbologie === "datamatrix")) { e.h = e.b = Math.min(e.b, e.h); }
    } else {
      e.x = begrenzen(runden(zug.x + dx), 0, Math.max(konfig.breite - e.b, 0));
      e.y = begrenzen(runden(zug.y + dy), 0, Math.max(konfig.hoehe - e.h, 0));
    }
    zeichnen();
  });
  function zugEnde() {
    if (!zug) { return; }
    var bewegt = zug.bewegt;
    zug = null;
    if (bewegt) { geaendertSetzen(); aktualisieren(); }
  }
  ebenen.addEventListener("pointerup", zugEnde);
  ebenen.addEventListener("pointercancel", zugEnde);
  buehne.addEventListener("pointerdown", function (ev) {
    if (ev.target === buehne || ev.target === bild || ev.target === ebenen) { auswahl = null; zeichnen(); panelZeichnen(); }
  });
  buehne.addEventListener("keydown", function (ev) {
    var e = finden(auswahl);
    if (!e) { return; }
    var s = ev.shiftKey ? 5 : RASTER, d = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s] }[ev.key];
    if (d) {
      ev.preventDefault();
      e.x = begrenzen(runden(+e.x + d[0]), 0, Math.max(konfig.breite - e.b, 0));
      e.y = begrenzen(runden(+e.y + d[1]), 0, Math.max(konfig.hoehe - e.h, 0));
      geaendertSetzen(); aktualisieren();
    } else if (ev.key === "Delete" || ev.key === "Backspace") {
      ev.preventDefault(); aktion("loeschen");
    }
  });

  /* ------------------------------------------------------------ Aktionen */
  function aktion(a) {
    var e = finden(auswahl);
    if (a === "speichern") { speichern(); return; }
    if (!e) { return; }
    var i = elemente.indexOf(e);
    if (a === "loeschen") { elemente.splice(i, 1); auswahl = null; }
    else if (a === "duplizieren") {
      var k = JSON.parse(JSON.stringify(e)); k.x = Math.min(+e.x + 2, konfig.breite - 1); k.y = Math.min(+e.y + 2, konfig.hoehe - 1);
      hinzufuegen(k); return;
    } else if (a === "nach-vorn") { elemente.splice(i, 1); elemente.push(e); }
    geaendertSetzen(); aktualisieren();
  }
  wurzel.querySelectorAll("[data-aktion]").forEach(function (b) {
    b.addEventListener("click", function () { aktion(b.getAttribute("data-aktion")); });
  });
  wurzel.querySelectorAll("[data-zoom]").forEach(function (b) {
    b.addEventListener("click", function () { zoom = begrenzen(zoom * (b.getAttribute("data-zoom") === "1" ? 1.25 : 0.8), 1, 16); zeichnen(); });
  });
  function speichern() {
    statusBox.textContent = "Speichere …"; statusBox.className = "ed-status small mt-2 text-muted";
    anfrage(konfig.url_speichern, { inhalt: { schema: 1, elemente: elemente }, kommentar: document.getElementById("ed-kommentar").value })
      .then(function (j) {
        if (j.fehler) { statusBox.textContent = j.fehler; statusBox.className = "ed-status small mt-2 text-danger"; return; }
        geaendert = false;
        document.getElementById("ed-version").textContent = j.version;
        document.getElementById("ed-kommentar").value = "";
        statusBox.textContent = j.meldung; statusBox.className = "ed-status small mt-2 text-success";
      }).catch(function () { statusBox.textContent = "Speichern fehlgeschlagen (Verbindung?)."; statusBox.className = "ed-status small mt-2 text-danger"; });
  }
  window.addEventListener("beforeunload", function (ev) { if (geaendert) { ev.preventDefault(); ev.returnValue = ""; } });
  window.addEventListener("resize", function () { zoomAnpassen(); zeichnen(); });

  zoomAnpassen();
  aktualisieren();
}());
