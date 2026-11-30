"""Schlanker, sicherer Markdown-Umsetzer für die Hilfetexte (Feature 16) – ohne externe Abhängigkeit.

Unterstützt: Überschriften (#–####), Absätze, Aufzählungen (-, *), nummerierte Listen (1.), Zitate/Hinweise
(> …), Codeblöcke (```), horizontale Linie (---), einfache Tabellen (| a | b |) sowie inline **fett**, *kursiv*,
`Code` und Links ``[Text](Ziel)``. Ziele: relative Pfade (/…), http(s), ``hilfe:<slug>`` (anderer Hilfeartikel)
und ``url:<namespace:name>`` (ERP-Seite per URL-Name). Jeglicher HTML-Code im Text wird maskiert.
"""
import re

from django.urls import NoReverseMatch, reverse
from django.utils.html import escape

_INLINE_CODE = re.compile(r"`([^`]+)`")
_FETT = re.compile(r"\*\*(.+?)\*\*")
_KURSIV = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_UEBERSCHRIFT = re.compile(r"^(#{1,4})\s+(.*)$")
_NUMMER = re.compile(r"^\d+[.)]\s+(.*)$")


def link_ziel(ziel):
    """Linkziel auflösen; unsichere Schemata (javascript: usw.) werden verworfen → ``None``."""
    if ziel.startswith("hilfe:"):
        try:
            return reverse("core:hilfe_artikel", args=[ziel[6:]])
        except NoReverseMatch:
            return None
    if ziel.startswith("url:"):
        try:
            return reverse(ziel[4:])
        except NoReverseMatch:
            return None
    if ziel.startswith(("/", "#", "https://", "http://", "mailto:")):
        return ziel
    return None


def _inline(text):
    """Inline-Formatierung auf bereits maskiertem Text."""
    codes = []

    def code_merken(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = _INLINE_CODE.sub(code_merken, text)

    def link(m):
        ziel = link_ziel(m.group(2).replace("&amp;", "&"))
        if ziel is None:
            return m.group(1)
        extern = ziel.startswith("http")
        zusatz = ' target="_blank" rel="noopener"' if extern else ""
        return f'<a href="{escape(ziel)}"{zusatz}>{m.group(1)}</a>'

    text = _LINK.sub(link, text)
    text = _FETT.sub(r"<strong>\1</strong>", text)
    text = _KURSIV.sub(r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{codes[int(m.group(1))]}</code>", text)


def _tabelle(zeilen):
    def zellen(z):
        return [c.strip() for c in z.strip().strip("|").split("|")]

    kopf, *rest = zeilen
    rest = [z for z in rest if not re.fullmatch(r"[\s|:-]+", z)]
    html = ['<div class="table-responsive"><table class="table table-sm table-bordered"><thead class="table-light"><tr>']
    html += [f"<th>{_inline(escape(c))}</th>" for c in zellen(kopf)]
    html.append("</tr></thead><tbody>")
    for z in rest:
        html.append("<tr>" + "".join(f"<td>{_inline(escape(c))}</td>" for c in zellen(z)) + "</tr>")
    html.append("</tbody></table></div>")
    return "".join(html)


def umwandeln(text, ueberschrift_versatz=0):
    """Markdown → HTML (sicher). ``ueberschrift_versatz`` verschiebt die Überschriftenebenen (z. B. im Panel)."""
    aus, absatz, liste, liste_typ, zitat, tabelle = [], [], [], None, [], []
    zeilen = (text or "").replace("\r\n", "\n").split("\n")
    i = 0

    def absatz_schliessen():
        if absatz:
            aus.append(f"<p>{_inline(escape(' '.join(absatz)))}</p>")
            absatz.clear()

    def liste_schliessen():
        nonlocal liste_typ
        if liste:
            klasse = ' class="ps-3"'
            aus.append(f"<{liste_typ}{klasse}>" + "".join(f"<li>{_inline(escape(e))}</li>" for e in liste)
                       + f"</{liste_typ}>")
            liste.clear()
        liste_typ = None

    def zitat_schliessen():
        if zitat:
            aus.append('<div class="alert alert-info py-2 small"><i class="bi bi-lightbulb me-1"></i>'
                       f"{_inline(escape(' '.join(zitat)))}</div>")
            zitat.clear()

    def tabelle_schliessen():
        if tabelle:
            aus.append(_tabelle(tabelle))
            tabelle.clear()

    def alles_schliessen():
        absatz_schliessen()
        liste_schliessen()
        zitat_schliessen()
        tabelle_schliessen()

    while i < len(zeilen):
        zeile = zeilen[i].rstrip()
        roh = zeile.strip()
        if roh.startswith("```"):
            alles_schliessen()
            block = []
            i += 1
            while i < len(zeilen) and not zeilen[i].strip().startswith("```"):
                block.append(zeilen[i])
                i += 1
            aus.append(f'<pre class="bg-light border rounded p-2 small"><code>{escape(chr(10).join(block))}</code></pre>')
        elif not roh:
            alles_schliessen()
        elif roh == "---":
            alles_schliessen()
            aus.append("<hr>")
        elif m := _UEBERSCHRIFT.match(roh):
            alles_schliessen()
            ebene = min(6, len(m.group(1)) + 1 + ueberschrift_versatz)  # h1 ist der Artikeltitel
            aus.append(f'<h{ebene} class="h{min(6, ebene + 1)} mt-3">{_inline(escape(m.group(2)))}</h{ebene}>')
        elif roh.startswith("|"):
            absatz_schliessen()
            liste_schliessen()
            zitat_schliessen()
            tabelle.append(roh)
        elif roh.startswith(">"):
            absatz_schliessen()
            liste_schliessen()
            tabelle_schliessen()
            zitat.append(roh.lstrip("> ").strip())
        elif roh[:2] in ("- ", "* ") or _NUMMER.match(roh):
            absatz_schliessen()
            zitat_schliessen()
            tabelle_schliessen()
            typ = "ul" if roh[:2] in ("- ", "* ") else "ol"
            if liste_typ and typ != liste_typ:
                liste_schliessen()
            liste_typ = typ
            liste.append(roh[2:].strip() if typ == "ul" else _NUMMER.match(roh).group(1))
        elif liste and zeile.startswith("  "):  # Fortsetzungszeile eines Listenpunkts
            liste[-1] += " " + roh
        else:
            liste_schliessen()
            zitat_schliessen()
            tabelle_schliessen()
            absatz.append(roh)
        i += 1
    alles_schliessen()
    return "\n".join(aus)


def nur_text(text):
    """Klartext für Suche und Vorschau (Markdown-Zeichen entfernt)."""
    text = _LINK.sub(r"\1", text or "")
    text = re.sub(r"[`*#>|]", " ", text)
    return re.sub(r"\s+", " ", text).strip()
