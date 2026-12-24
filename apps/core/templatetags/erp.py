"""Vorlagen-Filter des ERP (global als builtin geladen, also auch in DB-Belegvorlagen nutzbar)."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template
from django.db.models import Model
from django.utils.html import format_html

from apps.core.permissions import hat_recht as _hat_recht

register = template.Library()


def _deutsch(wert, stellen):
    try:
        d = Decimal(str(wert))
    except (InvalidOperation, TypeError, ValueError):
        return wert
    q = Decimal(1).scaleb(-stellen) if stellen else Decimal(1)
    d = d.quantize(q, rounding=ROUND_HALF_UP)
    text = f"{d:,.{stellen}f}"  # 1,234.56
    return text.replace(",", "§").replace(".", ",").replace("§", ".")


@register.filter
def zahl(wert, stellen=2):
    """1234.5 → „1.234,50“ (deutsches Zahlenformat)."""
    if wert in (None, ""):
        return ""
    return _deutsch(wert, int(stellen))


@register.filter
def menge(wert):
    """Menge ohne überflüssige Nachkommastellen: 2.000 → „2“, 1.250 → „1,25“."""
    if wert in (None, ""):
        return ""
    d = Decimal(str(wert)).normalize()
    stellen = max(0, -d.as_tuple().exponent)
    return _deutsch(d, min(stellen, 4))


@register.filter
def euro(wert):
    if wert in (None, ""):
        return ""
    return f"{_deutsch(wert, 2)} €"


@register.filter
def attr(obj, pfad):
    """Liest verschachtelte Attribute (`partner.name`), ruft Methoden auf, nutzt get_FOO_display."""
    for teil in str(pfad).split("."):
        if obj is None:
            return ""
        anzeige = f"get_{teil}_display"
        if isinstance(obj, Model) and hasattr(obj, anzeige) and getattr(obj, "_meta").get_field(teil).choices:
            obj = getattr(obj, anzeige)()
            continue
        obj = getattr(obj, teil, "")
        if callable(obj) and not isinstance(obj, Model):
            obj = obj()
    return obj


@register.simple_tag(takes_context=True)
def hat_recht(context, modul, aktion="lesen"):
    return _hat_recht(context["request"].user, modul, aktion)


@register.filter
def ist_bool(wert):
    return isinstance(wert, bool)


@register.filter
def get_item(mapping, schluessel):
    """Dictionary-Zugriff im Template: {{ d|get_item:k }}."""
    try:
        return mapping.get(schluessel)
    except AttributeError:
        return None


# Seitennavigation (UI-Modernisierung, Punkt 1): Gruppe „Mein Bereich" offen, wenn eine ihrer Seiten aktiv ist
NAV_MEIN_BEREICH = {"jobs:meine", "zeiterfassung:meine_zeiten", "personal:meine", "qualifikationen:meine",
                    "schichtplanung:mein", "core:freigaben"}


@register.filter
def nav_mein_aktiv(view_name):
    return view_name in NAV_MEIN_BEREICH


# Browser-Schnittstellen (UI-Modernisierung, Punkt 4)
@register.simple_tag
def kopieren(wert, name="Text", ohne_leerzeichen=False):
    """Kleine Schaltfläche „in die Zwischenablage kopieren" (Logik in static/js/erp-browser.js).

    {% kopieren beleg.nummer "Belegnummer" %} · {% kopieren konto.iban "IBAN" True %}
    Bei IBANs wird ohne Leerzeichen kopiert, damit das Einfügen in Bankformulare sicher klappt.
    Leere Werte erzeugen keine Schaltfläche.
    """
    text = "" if wert is None else str(wert).strip()
    if ohne_leerzeichen:
        text = "".join(text.split())
    if not text:
        return ""
    return format_html(
        '<button type="button" class="btn btn-link btn-sm p-0 ms-1 align-baseline erp-kopieren d-print-none" '
        'data-erp-kopieren="{0}" data-erp-kopieren-name="{1}" title="{1} kopieren" aria-label="{1} {0} kopieren">'
        '<i class="bi bi-clipboard" aria-hidden="true"></i></button>', text, name)


@register.simple_tag
def browser_aktionen(titel=""):
    """Schaltflächen „Drucken" (Browserdruck) und „Teilen" (nur sichtbar, wenn das Gerät es kann)."""
    return format_html(
        '<button type="button" class="btn btn-sm btn-outline-secondary d-print-none" data-erp-drucken '
        'title="Seite drucken (Browser)"><i class="bi bi-printer" aria-hidden="true"></i>'
        '<span class="visually-hidden">Seite drucken</span></button>'
        '<button type="button" class="btn btn-sm btn-outline-secondary d-print-none" data-erp-teilen=""'
        ' data-erp-teilen-titel="{0}" hidden title="Link teilen"><i class="bi bi-share" aria-hidden="true"></i>'
        '<span class="visually-hidden">Link teilen</span></button>', titel)
