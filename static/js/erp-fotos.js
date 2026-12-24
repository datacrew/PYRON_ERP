/*
 * Fotos zu Aufträgen (UI-Modernisierung, Punkt 5): Drag & Drop, Mehrfachauswahl, Kamera, Galerie mit Großansicht.
 *
 * Jede Datei wird einzeln per fetch hochgeladen (eigener Einmal-Token, siehe erp-formulare.js) – so bleibt jede
 * Anfrage unter dem Größenlimit des Reverse-Proxys und ein fehlerhaftes Bild hält die übrigen nicht auf.
 * Danach wird nur der Galeriebereich neu geladen. Ohne JavaScript sendet das Formular normal (Mehrfachauswahl).
 */
(function () {
  "use strict";
  if (window.ERP && window.ERP.fotosGeladen) return;
  var ERP = window.ERP = window.ERP || {};
  ERP.fotosGeladen = true;

  function mb(bytes) { return (bytes / 1048576).toLocaleString("de-DE", {maximumFractionDigits: 1}) + " MB"; }

  function statusZeile(form, text, art) {
    var li = document.createElement("li");
    li.className = art === "fehler" ? "text-danger" : (art === "ok" ? "text-success" : "text-body-secondary");
    li.textContent = text;
    form.querySelector(".erp-foto-status").appendChild(li);
    return li;
  }

  function galerieNeuLaden(form) {
    var bereich = form.closest(".erp-fotos");
    if (!bereich) return Promise.resolve();
    return fetch(bereich.getAttribute("data-galerie-url"), {headers: {"X-Requested-With": "XMLHttpRequest"}, credentials: "same-origin"})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var neu = doc.querySelector(".erp-fotos");
        if (!neu) return;
        var status = form.querySelector(".erp-foto-status");
        var ersatz = document.importNode(neu, true);
        bereich.replaceWith(ersatz);
        // Meldungen des letzten Uploads stehen lassen
        var neuerStatus = ersatz.querySelector(".erp-foto-status");
        if (neuerStatus && status) neuerStatus.replaceWith(status);
        einrichten(ersatz);
      })
      .catch(function () { window.location.reload(); });
  }

  function hochladen(form, dateien) {
    var maxMb = parseInt(form.getAttribute("data-max-mb"), 10) || 15;
    var maxAnzahl = parseInt(form.getAttribute("data-max-dateien"), 10) || 20;
    var liste = Array.prototype.slice.call(dateien || []);
    form.querySelector(".erp-foto-status").innerHTML = "";
    if (!liste.length) return;
    if (liste.length > maxAnzahl) {
      statusZeile(form, "Höchstens " + maxAnzahl + " Bilder auf einmal – bitte in mehreren Schritten hochladen.", "fehler");
      return;
    }
    var beschreibungFeld = form.querySelector("[name=beschreibung]");
    var beschreibung = beschreibungFeld ? beschreibungFeld.value : "";
    var erfolgreich = 0;
    form.classList.add("erp-foto-laedt");
    form.setAttribute("aria-busy", "true");
    var kette = Promise.resolve();
    liste.forEach(function (datei) {
      kette = kette.then(function () {
        if (datei.type && !/^image\//.test(datei.type)) {
          statusZeile(form, datei.name + ": kein Bild – übersprungen.", "fehler");
          return;
        }
        if (datei.size > maxMb * 1048576) {
          statusZeile(form, datei.name + ": " + mb(datei.size) + " ist größer als " + maxMb + " MB – übersprungen.", "fehler");
          return;
        }
        var zeile = statusZeile(form, datei.name + " wird hochgeladen …");
        var daten = new FormData();
        daten.append("fotos", datei, datei.name);
        daten.append("beschreibung", beschreibung);
        return ERP.senden(form.action, {method: "POST", body: daten, headers: {"Accept": "application/json"}})
          .then(function (r) {
            if (r.status === 413) throw new Error("Datei zu groß für den Server (Proxy-Limit).");
            return r.json().catch(function () { throw new Error("Server antwortet mit Status " + r.status); });
          })
          .then(function (d) {
            if (d.fotos && d.fotos.length) {
              erfolgreich += d.fotos.length;
              zeile.className = "text-success";
              zeile.textContent = datei.name + " hochgeladen.";
            } else {
              throw new Error((d.fehler && d.fehler[0] && d.fehler[0].meldung) || "Unbekannter Fehler.");
            }
          })
          .catch(function (e) {
            zeile.className = "text-danger";
            zeile.textContent = datei.name + ": " + (e && e.message && e.message !== "Failed to fetch" ? e.message : "Server nicht erreichbar.");
          });
      });
    });
    kette.then(function () {
      form.classList.remove("erp-foto-laedt");
      form.removeAttribute("aria-busy");
      form.querySelectorAll(".erp-foto-auswahl").forEach(function (i) { i.value = ""; });
      if (beschreibungFeld) beschreibungFeld.value = "";
      if (erfolgreich) return galerieNeuLaden(form);
    });
  }

  // ---------------------------------------------------------------- Großansicht (Bootstrap-Modal)
  var modal = null;
  function grossansicht(link) {
    if (!window.bootstrap || !bootstrap.Modal) { window.open(link.href, "_blank", "noopener"); return; }
    if (!modal) {
      var el = document.createElement("div");
      el.className = "modal fade erp-foto-modal";
      el.tabIndex = -1;
      el.setAttribute("aria-hidden", "true");
      el.setAttribute("aria-labelledby", "erp-foto-modal-titel");
      el.innerHTML =
        '<div class="modal-dialog modal-xl modal-dialog-centered modal-fullscreen-md-down"><div class="modal-content">' +
        '<div class="modal-header py-2"><h2 class="modal-title h6 text-truncate" id="erp-foto-modal-titel"></h2>' +
        '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Schließen"></button></div>' +
        '<div class="modal-body p-0 text-center position-relative">' +
        '<button type="button" class="btn btn-dark erp-foto-nav erp-foto-zurueck" aria-label="Vorheriges Foto"><i class="bi bi-chevron-left"></i></button>' +
        '<img class="img-fluid erp-foto-gross" alt="">' +
        '<button type="button" class="btn btn-dark erp-foto-nav erp-foto-vor" aria-label="Nächstes Foto"><i class="bi bi-chevron-right"></i></button></div>' +
        '<div class="modal-footer py-2 justify-content-between"><span class="small text-body-secondary erp-foto-info"></span>' +
        '<a class="btn btn-sm btn-outline-secondary erp-foto-download"><i class="bi bi-download"></i> Herunterladen</a></div>' +
        "</div></div>";
      document.body.appendChild(el);
      modal = {el: el, bs: new bootstrap.Modal(el)};
      el.querySelector(".erp-foto-zurueck").addEventListener("click", function () { blaettern(-1); });
      el.querySelector(".erp-foto-vor").addEventListener("click", function () { blaettern(1); });
      el.addEventListener("keydown", function (ev) {
        if (ev.key === "ArrowLeft") blaettern(-1);
        if (ev.key === "ArrowRight") blaettern(1);
      });
    }
    zeigen(link);
    modal.bs.show();
  }
  function zeigen(link) {
    modal.aktuell = link;
    var img = modal.el.querySelector(".erp-foto-gross");
    img.src = link.getAttribute("data-erp-foto");
    img.alt = link.getAttribute("data-titel") || "";
    modal.el.querySelector("#erp-foto-modal-titel").textContent = link.getAttribute("data-titel") || "Foto";
    modal.el.querySelector(".erp-foto-info").textContent = link.getAttribute("data-info") || "";
    modal.el.querySelector(".erp-foto-download").href = link.getAttribute("data-erp-foto") + "?download=1";
    var alle = geschwister(link);
    modal.el.querySelectorAll(".erp-foto-nav").forEach(function (b) { b.hidden = alle.length < 2; });
  }
  function geschwister(link) {
    var galerie = link.closest(".erp-galerie");
    return galerie ? Array.prototype.slice.call(galerie.querySelectorAll("[data-erp-foto]")) : [link];
  }
  function blaettern(schritt) {
    if (!modal || !modal.aktuell) return;
    var alle = geschwister(modal.aktuell);
    var i = alle.indexOf(modal.aktuell);
    zeigen(alle[(i + schritt + alle.length) % alle.length]);
  }

  // ---------------------------------------------------------------- Einrichtung
  function einrichten(wurzel) {
    (wurzel || document).querySelectorAll("form.erp-foto-upload").forEach(function (form) {
      if (form.dataset.erpFotoBereit || !window.fetch || !window.FormData || !ERP.senden) return;
      form.dataset.erpFotoBereit = "1";
      form.classList.add("erp-foto-js");
      var zone = form.querySelector(".erp-dropzone");
      form.querySelectorAll(".erp-foto-auswahl").forEach(function (input) {
        input.addEventListener("change", function () { hochladen(form, input.files); });
      });
      form.addEventListener("submit", function (ev) {
        // Falls doch abgeschickt wird (Enter im Beschreibungsfeld): ausgewählte Dateien per fetch senden
        ev.preventDefault();
        var dateien = [];
        form.querySelectorAll(".erp-foto-auswahl").forEach(function (i) { dateien = dateien.concat(Array.prototype.slice.call(i.files)); });
        hochladen(form, dateien);
      });
      ["dragenter", "dragover"].forEach(function (typ) {
        zone.addEventListener(typ, function (ev) {
          if (!ev.dataTransfer || Array.prototype.indexOf.call(ev.dataTransfer.types || [], "Files") < 0) return;
          ev.preventDefault();
          ev.dataTransfer.dropEffect = "copy";
          zone.classList.add("erp-dropzone-aktiv");
        });
      });
      ["dragleave", "dragend"].forEach(function (typ) {
        zone.addEventListener(typ, function (ev) {
          if (!zone.contains(ev.relatedTarget)) zone.classList.remove("erp-dropzone-aktiv");
        });
      });
      zone.addEventListener("drop", function (ev) {
        ev.preventDefault();
        zone.classList.remove("erp-dropzone-aktiv");
        if (ev.dataTransfer && ev.dataTransfer.files) hochladen(form, ev.dataTransfer.files);
      });
    });
  }

  document.addEventListener("click", function (ev) {
    var link = ev.target.closest("[data-erp-foto]");
    if (!link || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) return;
    ev.preventDefault();
    grossansicht(link);
  });
  // Ein daneben fallengelassenes Bild soll nicht die Seite verlassen (Browser würde es sonst öffnen)
  window.addEventListener("dragover", function (ev) { if (document.querySelector(".erp-dropzone")) ev.preventDefault(); });
  window.addEventListener("drop", function (ev) { if (document.querySelector(".erp-dropzone") && !ev.target.closest(".erp-dropzone")) ev.preventDefault(); });

  document.addEventListener("erp:bereich-ersetzt", function () { einrichten(); });
  // Dieses Skript steht im Inhalt und läuft daher vor erp-formulare.js (ERP.senden) – erst nach DOMContentLoaded
  // einrichten; „load" als Sicherheitsnetz (einrichten ist mehrfach aufrufbar).
  if (document.readyState === "complete") einrichten();
  else {
    document.addEventListener("DOMContentLoaded", function () { einrichten(); });
    window.addEventListener("load", function () { einrichten(); });
  }
})();
