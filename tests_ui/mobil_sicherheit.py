#!/usr/bin/env python3
"""Mobile Sichtprüfung der Zwei-Faktor-Anmeldung (P5 / E10) bei 360 px und 768 px.

Durchläuft Anmeldeseite, Kontoseite, Passwortwechsel, Verwaltung (Übersicht, Richtlinie, Protokoll) und den
kompletten Einrichtungsablauf (QR-Code → Code bestätigen → Wiederherstellungscodes → Abmelden → zweiter Faktor).
Prüfung wie tests_ui/mobil_check.py (Überlauf, Touch-Ziele ≥ 44 px). Verändert den Demo-Benutzer: Er hat danach
ein Gerät – nur gegen eine Demodatenbank laufen lassen.

Aufruf (Server läuft, Demodaten geladen):
    python3 tests_ui/mobil_sicherheit.py [--basis http://127.0.0.1:8001] [--benutzer admin] [--kennwort 'Admin!2026']
"""
import argparse
import sys
import time

import pyotp
from playwright.sync_api import sync_playwright

from mobil_check import BREITEN, PRUEFUNG, SCREENSHOTS


def pruefen(page, name, breite, ergebnisse):
    page.wait_for_timeout(300)
    r = page.evaluate(PRUEFUNG)
    r.update(pfad=name, breite=breite, url=page.url)
    page.screenshot(path=str(SCREENSHOTS / f"mobil_{breite}_sicherheit_{name}.png"), full_page=True)
    ergebnisse.append(r)
    print(f"{breite:>4} px {'ÜBERLAUF' if r['ueberlauf'] else 'ok':8} {name:22} {page.url}"
          + (f"  breit: {r['breit']}" if r["breit"] else "") + (f"  <44px: {r['zuKlein']}" if r["zuKlein"] else ""))


def anmelden(page, basis, benutzer, kennwort):
    page.goto(basis + "/anmelden/")
    page.fill("#id_username", benutzer)
    page.fill("#id_password", kennwort)
    page.click("main form button")
    page.wait_for_load_state("load")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--basis", default="http://127.0.0.1:8001")
    ap.add_argument("--benutzer", default="admin")
    ap.add_argument("--kennwort", default="Admin!2026")
    a = ap.parse_args()
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    ergebnisse, geheimnis, codes = [], None, []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for breite in BREITEN:
            ctx = browser.new_context(viewport={"width": breite, "height": 800}, is_mobile=breite < 768,
                                      has_touch=True, device_scale_factor=1, locale="de-DE")
            page = ctx.new_page()
            page.goto(a.basis + "/anmelden/")
            pruefen(page, "anmelden", breite, ergebnisse)
            anmelden(page, a.basis, a.benutzer, a.kennwort)
            if "zweiter-faktor" in page.url:
                pruefen(page, "zweiter_faktor", breite, ergebnisse)
                page.fill("main input[name=code]", codes.pop() if codes else pyotp.TOTP(geheimnis).now())
                page.click("main form button.btn-primary")
                page.wait_for_load_state("load")
            for name, pfad in (("konto", "/konto/sicherheit/"), ("uebersicht", "/verwaltung/sicherheit/"),
                               ("richtlinie", "/verwaltung/sicherheit/richtlinie/"),
                               ("protokoll", "/verwaltung/sicherheit/protokoll/")):
                page.goto(a.basis + pfad)
                pruefen(page, name, breite, ergebnisse)
            page.goto(a.basis + "/konto/sicherheit/")
            link = page.locator('main a[href^="/konto/"][href$="/"]:not([href*="sicherheit"])').first
            if link.count():
                page.goto(a.basis + link.get_attribute("href"))
                pruefen(page, "kennwort_aendern", breite, ergebnisse)
                page.goto(a.basis + "/konto/sicherheit/")
            page.click('main form[action$="/einrichten/"] button')
            page.wait_for_load_state("load")
            pruefen(page, "einrichten", breite, ergebnisse)
            if geheimnis is None:  # erster Durchlauf: Gerät bestätigen, Codes merken, erneut mit 2FA anmelden
                geheimnis = page.inner_text("#setup-key").replace(" ", "").strip()
                page.fill("main input[name=code]", pyotp.TOTP(geheimnis).now())
                page.click("main form button.btn-primary")
                page.wait_for_load_state("load")
                codes = [c.strip() for c in page.locator("#codes .col").all_inner_texts()]
                pruefen(page, "codes", breite, ergebnisse)
            ctx.close()
            time.sleep(1)
        browser.close()
    fehler = sum(1 for r in ergebnisse if r["ueberlauf"] or r["zuKlein"])
    print(f"\n{len(ergebnisse)} Seitenaufrufe, {fehler} mit Überlauf oder zu kleinen Touch-Zielen")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
