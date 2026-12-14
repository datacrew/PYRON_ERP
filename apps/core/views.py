from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse

from . import onboarding
from .forms import BenutzerForm, ErpModelForm, LdapZuordnungForm, RolleForm
from .models import AKTIONEN, AuditLog, GruppenProfil, LdapGruppenZuordnung, LdapKonto, Mandant, Modul, Rolle
from .permissions import hat_recht, recht_erforderlich, rechte_cache_leeren, rechte_fuer
from .rechte import (als_matrix, matrix_aus_post, matrix_zeilen, modulrechte_setzen, modulrechte_von,
                     permissions_sicherstellen)

User = get_user_model()


def _modul_url(modul):
    try:
        return reverse(modul.url_name) if modul.url_name else reverse("core:platzhalter", args=[modul.code])
    except NoReverseMatch:
        return reverse("core:platzhalter", args=[modul.code])


def _modul_hinweise(request, kacheln):
    """Sammelt Hinweise der Module (AppConfig.erp_modul["dashboard"] = Pfad zu einer Funktion(request))."""
    from django.apps import apps
    from django.utils.module_loading import import_string

    erlaubt = {k["modul"].code for k in kacheln}
    hinweise = []
    for cfg in apps.get_app_configs():
        info = getattr(cfg, "erp_modul", None) or {}
        if info.get("dashboard") and info["code"] in erlaubt:
            for h in import_string(info["dashboard"])(request)[:8]:
                hinweise.append({**h, "modul": info["name"]})
    return hinweise


def _kz_stammdaten():
    from apps.stammdaten.models import Artikel, Geschaeftspartner

    return {"Artikel": Artikel.objects.filter(aktiv=True).count(),
            "Geschäftspartner": Geschaeftspartner.objects.filter(aktiv=True).count()}


def _kz_belege():
    from django.db.models import Count, Q

    from apps.belege.models import Beleg

    n = Beleg.objects.aggregate(e=Count("pk", filter=Q(status=Beleg.Status.ENTWURF)),
                                f=Count("pk", filter=Q(status=Beleg.Status.FESTGESCHRIEBEN)))
    return {"Belege im Entwurf": n["e"], "Festgeschriebene Belege": n["f"]}


def _kz_einkauf():
    from apps.einkauf.models import Bestellung

    return {"Offene Bestellungen": Bestellung.objects.filter(
        typ=Bestellung.Typ.BESTELLUNG, status__in=Bestellung.OFFENE_STATI).count()}


def _kz_wareneingang():
    from apps.wareneingang.models import WEPosition

    return {"Offene QS-Prüfungen": WEPosition.objects.filter(qs_status=WEPosition.QS.OFFEN).count()}


def _kz_lager():
    from django.db.models import F, Sum

    from apps.lager.models import ArtikelLager

    wert = ArtikelLager.objects.aggregate(s=Sum(F("bestand_gesamt") * F("durchschnittspreis")))["s"] or 0
    return {"Lagerwert": f"{wert:,.2f} €".replace(",", "§").replace(".", ",").replace("§", ".")}


def _kz_produktion():
    from apps.produktion.models import Fertigungsauftrag, Stempelung

    return {"Offene Fertigungsaufträge": Fertigungsauftrag.objects.filter(
        status__in=Fertigungsauftrag.OFFENE_STATI).count(),
        "Angestempelt": Stempelung.objects.filter(ende__isnull=True).count()}


def _kz_fibu():
    from apps.fibu.services import euro
    from apps.fibu.views import kennzahlen_dashboard

    k = kennzahlen_dashboard()
    return {"Offene Forderungen": euro(k["debitoren"]), "Offene Verbindlichkeiten": euro(k["kreditoren"]),
            "Bankbestand": euro(k["liquiditaet"])}


# Reihenfolge = Anzeige auf der Startseite; jeder Block nur bei Leserecht auf das Modul
DASHBOARD_KENNZAHLEN = [("stammdaten", _kz_stammdaten), ("belege", _kz_belege), ("einkauf", _kz_einkauf),
                        ("wareneingang", _kz_wareneingang), ("lager", _kz_lager),
                        ("produktion", _kz_produktion), ("fibu", _kz_fibu)]


def _dashboard_kennzahlen(user, neu=False):
    """Kennzahlen der Startseite – je Modul-Block für alle Benutzer gemeinsam gecacht (Standard 10 Minuten).

    Es werden nur Zähler/Summen für die Übersicht abgelegt, keine Belege oder Buchungen. Liefert die Werte und
    den ältesten Berechnungszeitpunkt („Stand“).
    """
    from .cache import kennzahl

    werte, stand = {}, None
    for modul, berechnen in DASHBOARD_KENNZAHLEN:
        if hat_recht(user, modul):
            w, s = kennzahl(f"dashboard:{modul}", berechnen, neu=neu)
            werte.update(w)
            stand = s if stand is None or s < stand else stand
    return werte, stand


@login_required
def platzhalter(request, code):
    modul = get_object_or_404(Modul, code=code)
    if not modul.aktiv:
        raise Http404("Modul ist deaktiviert.")
    if not hat_recht(request.user, code, "lesen"):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    if modul.url_name:  # Modul inzwischen umgesetzt → auf die echte Startseite weiterleiten
        return redirect(modul.url_name)
    return render(request, "core/platzhalter.html", {"modul": modul})


# ---------------------------------------------------------------- Verwaltung

@recht_erforderlich("verwaltung")
def verwaltung(request):
    return render(request, "core/verwaltung.html", {
        "anzahl_benutzer": User.objects.count(),
        "anzahl_rollen": Rolle.objects.count(),
        "anzahl_module": Modul.objects.count(),
    })


@recht_erforderlich("verwaltung")
def benutzer_liste(request):
    benutzer = User.objects.select_related("ldap_konto").prefetch_related("groups").order_by("username")
    return render(request, "core/benutzer_liste.html", {"benutzer": benutzer})


def _gruppenrechte(gruppen):
    """Vereinigung der Modulrechte mehrerer Gruppen (für die Anzeige „über Gruppe“)."""
    from django.contrib.auth.models import Permission

    qs = Permission.objects.filter(group__in=gruppen, codename__startswith="modul_").values_list("codename", flat=True)
    return als_matrix(qs)


@recht_erforderlich("verwaltung", "aendern")
def benutzer_bearbeiten(request, pk=None):
    """Benutzer mit Gruppenzuordnung, optionalen Direktrechten und Anzeige der wirksamen Rechte."""
    user = get_object_or_404(User, pk=pk) if pk else User()
    form = BenutzerForm(request.POST or None, instance=user)
    module = list(Modul.objects.all())
    permissions_sicherstellen(module)
    if request.method == "POST" and form.is_valid():
        if user.pk == request.user.pk and not form.cleaned_data["is_active"]:
            form.add_error("is_active", "Sie können sich nicht selbst deaktivieren.")
        else:
            with transaction.atomic():
                gespeichert = form.save()
                modulrechte_setzen(gespeichert, matrix_aus_post(request.POST, module, "d"))
                if not form.ist_ldap and form.cleaned_data.get("passwort"):
                    from . import sicherheit

                    sicherheit.passwort_geaendert(gespeichert, durch=request.user, request=request)
            rechte_cache_leeren(request.user)
            messages.success(request, f"Benutzer „{gespeichert.username}“ gespeichert.")
            return redirect("core:benutzer_liste")
    direkt = matrix_aus_post(request.POST, module, "d") if request.method == "POST" else modulrechte_von(user)
    geerbt = _gruppenrechte(user.groups.all()) if user.pk else {}
    wirksam = None
    if user.pk:
        user._erp_rechte = None
        wirksam = [(m, sorted(rechte_fuer(user).get(m.code, ()), key=[a for a, _ in AKTIONEN].index))
                   for m in module]
    return render(request, "core/benutzer_formular.html", {
        "form": form, "benutzer_obj": user, "aktionen": AKTIONEN, "aktion_label": dict(AKTIONEN),
        "direkt_zeilen": matrix_zeilen(module, direkt, geerbt), "hat_direktrechte": any(direkt.values()),
        "wirksam": wirksam, "ldap_konto": LdapKonto.objects.filter(benutzer=user).first() if user.pk else None,
        "ldap_gruppen_namen": _ldap_gruppen_namen(user),
        "einfuehrung": onboarding.status(user) if user.pk else None,
    })


def _ldap_gruppen_namen(user):
    """Namen der ERP-Gruppen, die die LDAP-Synchronisation dem Benutzer vergeben hat."""
    konto = LdapKonto.objects.filter(benutzer=user).first() if user.pk else None
    if not konto or not konto.sync_gruppen:
        return []
    return list(Rolle.objects.filter(pk__in=konto.sync_gruppen).order_by("name").values_list("name", flat=True))


# ---------------------------------------------------------------- LDAP / Active Directory (Feature 4)

def _ldap_status():
    """Konfigurationsübersicht für die Oberfläche – ohne Passwörter."""
    from django.conf import settings

    if not getattr(settings, "ERP_LDAP_AKTIV", False):
        return {"aktiv": False}
    suche = getattr(settings, "AUTH_LDAP_USER_SEARCH", None)
    return {
        "aktiv": True,
        "server": settings.AUTH_LDAP_SERVER_URI,
        "starttls": getattr(settings, "AUTH_LDAP_START_TLS", False),
        "zertifikat": getattr(settings, "ERP_LDAP_ZERTIFIKAT_PRUEFEN", True),
        "timeout": getattr(settings, "ERP_LDAP_TIMEOUT", 5),
        "bind_dn": getattr(settings, "AUTH_LDAP_BIND_DN", "") or "anonym",
        "suchbasis": getattr(suche, "base_dn", "") or getattr(settings, "AUTH_LDAP_USER_DN_TEMPLATE", ""),
        "gruppen_typ": getattr(settings, "ERP_LDAP_GRUPPEN_TYP", "memberof"),
        "gruppen_modus": getattr(settings, "ERP_LDAP_GRUPPEN_MODUS", "ergaenzen"),
        "pflichtgruppe": getattr(settings, "ERP_LDAP_PFLICHTGRUPPE", ""),
    }


@recht_erforderlich("verwaltung")
def ldap_verwaltung(request):
    zuordnungen = LdapGruppenZuordnung.objects.select_related("gruppe").order_by("ldap_gruppe", "gruppe__name")
    return render(request, "core/ldap.html", {
        "status": _ldap_status(), "zuordnungen": zuordnungen,
        "anzahl_ldap_benutzer": LdapKonto.objects.count(),
        "darf_aendern": hat_recht(request.user, "verwaltung", "aendern"),
        "darf_loeschen": hat_recht(request.user, "verwaltung", "loeschen"),
    })


@recht_erforderlich("verwaltung", "aendern")
def ldap_zuordnung_bearbeiten(request, pk=None):
    zuordnung = get_object_or_404(LdapGruppenZuordnung, pk=pk) if pk else LdapGruppenZuordnung()
    form = LdapZuordnungForm(request.POST or None, instance=zuordnung)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "LDAP-Gruppenzuordnung gespeichert. Sie wirkt ab der nächsten Anmeldung "
                                  "bzw. nach „manage.py erp_ldap_sync“.")
        return redirect("core:ldap")
    return render(request, "core/formular_einfach.html", {
        "form": form, "titel": "LDAP-Gruppenzuordnung", "zurueck": reverse("core:ldap")})


@recht_erforderlich("verwaltung", "loeschen")
def ldap_zuordnung_loeschen(request, pk):
    zuordnung = get_object_or_404(LdapGruppenZuordnung, pk=pk)
    if request.method == "POST":
        zuordnung.delete()
        messages.success(request, "LDAP-Gruppenzuordnung gelöscht. Bereits vergebene Gruppen werden bei der "
                                  "nächsten Anmeldung entfernt, sofern LDAP sie vergeben hatte.")
    return redirect("core:ldap")


@recht_erforderlich("verwaltung")
def rollen_liste(request):
    rollen = list(Rolle.objects.select_related("erp_profil").prefetch_related("permissions", "user_set"))
    namen = dict(Modul.objects.values_list("code", "name"))
    for r in rollen:
        matrix = als_matrix(r.permissions.all())
        r.module_namen = [namen[c] for c in namen if c in matrix]
        r.anzahl_mitglieder = len(r.user_set.all())
    return render(request, "core/rollen_liste.html", {"rollen": rollen})


@recht_erforderlich("verwaltung", "aendern")
def rolle_bearbeiten(request, pk=None):
    """Gruppe (Berechtigungsprofil) mit Rechte-Matrix (Modul × Aktion) und Mitgliedern bearbeiten."""
    rolle = get_object_or_404(Rolle, pk=pk) if pk else Rolle()
    vorlage = None
    if not pk and request.GET.get("vorlage"):
        vorlage = Rolle.objects.filter(pk=request.GET["vorlage"]).first()
    form = RolleForm(request.POST or None, instance=rolle)
    module = list(Modul.objects.all())
    permissions_sicherstellen(module)
    alle_benutzer = User.objects.order_by("username")
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            rolle = form.save()
            modulrechte_setzen(rolle, matrix_aus_post(request.POST, module))
            GruppenProfil.objects.filter(gruppe=rolle).update(bekannte_module=sorted(m.code for m in module))
            rolle.user_set.set(User.objects.filter(pk__in=request.POST.getlist("benutzer")))
        rechte_cache_leeren(request.user)
        messages.success(request, f"Gruppe „{rolle}“ mit Rechten und Mitgliedern gespeichert.")
        return redirect("core:rollen_liste")
    if request.method == "POST":
        rechte = matrix_aus_post(request.POST, module)
    else:
        rechte = modulrechte_von(rolle if rolle.pk else vorlage)
    mitglieder = set(rolle.user_set.values_list("pk", flat=True)) if rolle.pk else set()
    return render(request, "core/rolle_formular.html", {
        "form": form, "rolle": rolle, "vorlage": vorlage, "matrix": matrix_zeilen(module, rechte),
        "aktionen": AKTIONEN, "alle_benutzer": alle_benutzer, "mitglieder": mitglieder,
    })


@recht_erforderlich("verwaltung", "loeschen")
def rolle_loeschen(request, pk):
    rolle = get_object_or_404(Rolle, pk=pk)
    if request.method == "POST":
        rolle.delete()
        messages.success(request, f"Gruppe „{rolle}“ gelöscht. Die Mitglieder behalten ihre übrigen Gruppen.")
    return redirect("core:rollen_liste")


@recht_erforderlich("verwaltung")
def module_verwalten(request):
    if request.method == "POST":
        if not hat_recht(request.user, "verwaltung", "aendern"):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        modul = get_object_or_404(Modul, pk=request.POST.get("modul"))
        if modul.pflicht:
            messages.error(request, f"Das Pflichtmodul „{modul}“ kann nicht deaktiviert werden.")
        else:
            modul.aktiv = not modul.aktiv
            modul.save(update_fields=["aktiv"])
            messages.success(request, f"Modul „{modul}“ ist jetzt {'aktiv' if modul.aktiv else 'deaktiviert'}.")
        return redirect("core:module")
    return render(request, "core/module.html", {"module": Modul.objects.all()})


class MandantForm(ErpModelForm):
    class Meta:
        model = Mandant
        fields = "__all__"


@recht_erforderlich("verwaltung")
def mandant_bearbeiten(request):
    mandant = Mandant.aktuell() or Mandant(name="Meine Firma GmbH")
    form = MandantForm(request.POST or None, instance=mandant)
    if request.method == "POST":
        if not hat_recht(request.user, "verwaltung", "aendern"):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        if form.is_valid():
            form.save()
            messages.success(request, "Firmendaten gespeichert.")
            return redirect("core:verwaltung")
    return render(request, "core/formular_einfach.html",
                  {"form": form, "titel": "Firmendaten (Mandant)", "zurueck": reverse("core:verwaltung")})


@recht_erforderlich("verwaltung")
def audit_log(request):
    qs = AuditLog.objects.select_related("benutzer")
    for feld in ("app_label", "aktion", "benutzername"):
        wert = request.GET.get(feld)
        if wert:
            qs = qs.filter(**{feld: wert})
    if request.GET.get("objekt"):
        qs = qs.filter(objekt_text__icontains=request.GET["objekt"])
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "core/audit_log.html", {"seite": seite, "page_obj": seite, "aktionen": AuditLog.AKTIONEN})


@login_required
def suche(request):
    """Globale Suche in der Kopfzeile: Artikel, Geschäftspartner, Belegnummern und DMS-Dokumente – je nach Leserecht."""
    from django.db.models import Q

    q = (request.GET.get("q") or "").strip()
    gruppen = []
    if len(q) >= 2:
        u = request.user

        def gruppe(titel, icon, eintraege):
            if eintraege:
                gruppen.append({"titel": titel, "icon": icon, "eintraege": eintraege})

        if hat_recht(u, "stammdaten"):
            from apps.stammdaten.models import Artikel, Geschaeftspartner

            gruppe("Artikel", "bi-box", [
                (f"{a.artikelnummer} – {a.bezeichnung}", reverse("stammdaten:artikel_bearbeiten", args=[a.pk]))
                for a in Artikel.objects.filter(Q(artikelnummer__icontains=q) | Q(bezeichnung__icontains=q))[:15]])
            gruppe("Geschäftspartner", "bi-people", [
                (f"{p.nummer} – {p.name}", reverse("stammdaten:partner_bearbeiten", args=[p.pk]))
                for p in Geschaeftspartner.objects.filter(Q(nummer__icontains=q) | Q(name__icontains=q))[:15]])
        if hat_recht(u, "belege"):
            from apps.belege.models import Beleg

            gruppe("Belege", "bi-file-earmark-text", [
                (f"{b} – {b.partner.name if b.partner_id else ''}", reverse("belege:detail", args=[b.pk]))
                for b in Beleg.objects.select_related("partner").filter(nummer__icontains=q)[:15]])
        if hat_recht(u, "vertrieb"):
            from apps.vertrieb.models import Auftrag

            gruppe("Kundenaufträge", "bi-cart", [
                (f"{a.nummer} – {a.partner.name}", reverse("vertrieb:auftrag", args=[a.pk]))
                for a in Auftrag.objects.select_related("partner").filter(nummer__icontains=q)[:15]])
        if hat_recht(u, "einkauf"):
            from apps.einkauf.models import Bestellung

            gruppe("Bestellungen / Anfragen", "bi-truck", [
                (str(b), reverse("einkauf:detail", args=[b.pk]))
                for b in Bestellung.objects.filter(nummer__icontains=q)[:15]])
        if hat_recht(u, "produktion"):
            from apps.produktion.models import Fertigungsauftrag

            gruppe("Fertigungsaufträge", "bi-gear", [
                (str(f), reverse("produktion:detail", args=[f.pk]))
                for f in Fertigungsauftrag.objects.filter(nummer__icontains=q)[:15]])
        if hat_recht(u, "dms"):
            from apps.dms import services as dms
            from apps.dms.models import Dokument

            gruppe("Dokumente (DMS)", "bi-archive", [  # Nummer, Titel und Volltext (OCR-Text)
                (f"{d.nummer} – {d.titel}", reverse("dms:detail", args=[d.pk]))
                for d in dms.suchen(Dokument.objects.all(), q)[:15]])
        if hat_recht(u, "vertrieb"):
            from apps.vertrieb.models import Lieferung

            gruppe("Lieferscheine", "bi-box-seam", [
                (f"{lf.nummer} – {lf.name}", reverse("vertrieb:lieferschein", args=[lf.pk]))
                for lf in Lieferung.objects.select_related("beleg").filter(beleg__nummer__icontains=q)[:15]])
        if hat_recht(u, "versand"):
            from apps.versand.models import Tour

            gruppe("Touren", "bi-truck-front", [
                (f"{t.nummer} – {t.datum:%d.%m.%Y}", reverse("versand:tour", args=[t.pk]))
                for t in Tour.objects.filter(nummer__icontains=q)[:15]])
        if hat_recht(u, "wareneingang"):
            from apps.wareneingang.models import Wareneingang

            gruppe("Wareneingänge", "bi-box-arrow-in-down", [
                (f"{w.nummer} – {w.lieferant.name} (LS {w.lieferschein_nr})", reverse("wareneingang:detail", args=[w.pk]))
                for w in Wareneingang.objects.select_related("lieferant").filter(
                    Q(nummer__icontains=q) | Q(lieferschein_nr__icontains=q))[:15]])
        if hat_recht(u, "qualitaet"):
            from apps.qualitaet.models import Abweichung

            gruppe("Abweichungen (Lieferantenqualität)", "bi-award", [
                (f"{a.nummer} – {a.lieferant.name}: {a.titel}", reverse("qualitaet:abweichung", args=[a.pk]))
                for a in Abweichung.objects.select_related("lieferant").filter(
                    Q(nummer__icontains=q) | Q(titel__icontains=q))[:15]])
        # Anlagen, Investitionen (Feature 2) und Projekte (Feature 3) in einer Abfrage (UNION) – je nach Recht werden
        # nur die erlaubten Teile verbunden; so bleibt das Listenbudget der Suche eingehalten.
        from django.db.models import CharField, Value

        teile = []
        if hat_recht(u, "anlagen"):
            from apps.anlagen.models import Anlage, Investition

            teile.append(Anlage.objects.filter(Q(inventarnummer__icontains=q) | Q(bezeichnung__icontains=q)
                                               | Q(seriennummer__icontains=q))
                         .annotate(typ=Value("A", output_field=CharField()))
                         .values_list("typ", "pk", "inventarnummer", "bezeichnung")[:15])
            teile.append(Investition.objects.filter(Q(nummer__icontains=q) | Q(titel__icontains=q))
                         .annotate(typ=Value("I", output_field=CharField()))
                         .values_list("typ", "pk", "nummer", "titel")[:15])
        if hat_recht(u, "projekte"):
            from apps.projekte.models import Projekt

            teile.append(Projekt.objects.filter(Q(nummer__icontains=q) | Q(titel__icontains=q)
                                                | Q(kostenstelle__iexact=q))
                         .annotate(typ=Value("P", output_field=CharField()))
                         .values_list("typ", "pk", "nummer", "titel").order_by("-start")[:15])
        if hat_recht(u, "workflows"):  # Feature 10: Freigabevorgänge (WF-Nummer)
            from apps.workflows.models import Workflowinstanz

            teile.append(Workflowinstanz.objects.filter(Q(nummer__icontains=q) | Q(objekt_text__icontains=q))
                         .annotate(typ=Value("W", output_field=CharField()))
                         .values_list("typ", "pk", "nummer", "objekt_text").order_by("-gestartet_am")[:15])
        if teile:
            treffer = list(teile[0].union(*teile[1:], all=True) if len(teile) > 1 else teile[0])
            ziele = {"A": "anlagen:anlage", "I": "anlagen:investition", "P": "projekte:projekt",
                     "W": "workflows:vorgang"}
            gruppe("Anlagen & Investitionen", "bi-building-gear", [
                (f"{nr} – {text}", reverse(ziele[typ], args=[pk])) for typ, pk, nr, text in treffer if typ in "AI"])
            gruppe("Projekte", "bi-kanban", [
                (f"{nr} – {text}", reverse(ziele[typ], args=[pk])) for typ, pk, nr, text in treffer if typ == "P"])
            gruppe("Freigabevorgänge", "bi-diagram-3", [
                (f"{nr} – {text}", reverse(ziele[typ], args=[pk])) for typ, pk, nr, text in treffer if typ == "W"])
        if hat_recht(u, "lager"):
            from apps.lager.models import Charge

            # Feature 7: Treffer führen auf die Chargen-Detailseite (Bestand, Sperre, Rückverfolgung); ein gescannter
            # Chargen-/Seriennummern-Code springt dank exaktem Textanfang direkt dorthin.
            gruppe("Chargen / Seriennummern", "bi-upc", [
                (f"{c.chargennummer} – {c.artikel.artikelnummer} {c.artikel.bezeichnung}"
                 f"{' (gesperrt)' if c.gesperrt else ''}",
                 reverse("lager:charge_detail", args=[c.pk]))
                for c in Charge.objects.select_related("artikel").filter(
                    Q(chargennummer__icontains=q) | Q(lieferantencharge__icontains=q))[:15]])
        if request.GET.get("scan"):
            ziel = _scan_ziel(q, gruppen)
            if ziel:
                return redirect(ziel)
    return render(request, "core/suche.html", {"q": q, "gruppen": gruppen, "scan": bool(request.GET.get("scan"))})


def _scan_ziel(q, gruppen):
    """Scan-Sprung (Feature 15): Nach dem Scannen eines Codes direkt zum Datensatz springen, wenn er eindeutig ist –
    zuerst ein exakter Treffer der Nummer (Text beginnt mit dem Code), sonst der einzige Treffer überhaupt."""
    alle = [(text, url) for g in gruppen for text, url in g["eintraege"]]
    code = q.lower()
    exakt = {url for text, url in alle if text.lower() == code or text.lower().startswith(code + " ")}
    if len(exakt) == 1:
        return exakt.pop()
    if len(alle) == 1:
        return alle[0][1]
    return None


# Offene Freigaben (Feature 15): (Modul, Titel, Symbol, Modellpfad, Filter, Detail-URL, Listen-URL mit Query)
# Nur eine Sprungliste – freigegeben, festgeschrieben oder geprüft wird ausschließlich auf den bestehenden
# Detailseiten mit deren Rechte- und GoBD-Prüfungen.
FREIGABE_QUELLEN = [
    ("belege", "Belege im Entwurf", "bi-receipt", "belege.Beleg", {"status": "ENTWURF"},
     "belege:detail", ("belege:liste", "?status=ENTWURF")),
    ("einkauf", "Bestellungen im Entwurf", "bi-cart", "einkauf.Bestellung", {"status": "ENTWURF"},
     "einkauf:detail", ("einkauf:liste", "?status=ENTWURF")),
    ("produktion", "Fertigungsaufträge im Entwurf", "bi-gear", "produktion.Fertigungsauftrag", {"status": "ENTWURF"},
     "produktion:detail", ("produktion:liste", "?status=ENTWURF")),
    ("versand", "Touren zur Freigabe", "bi-truck", "versand.Tour", {"status": "GEPLANT"},
     "versand:tour", ("versand:index", "")),
    ("wareneingang", "Qualitätsprüfung offen", "bi-clipboard-check", "wareneingang.WEPosition", {"qs_status": "OFFEN"},
     None, ("wareneingang:index", "")),
    ("fibu", "Eingangsrechnungen erfasst", "bi-file-earmark-text", "fibu.Eingangsrechnung", {"status": "ERFASST"},
     "fibu:er", ("fibu:er_liste", "?status=ERFASST")),
    ("fibu", "Buchungen nicht festgeschrieben", "bi-journal-check", "fibu.Buchung", {"status": "ERFASST"},
     "fibu:buchung", ("fibu:buchungen", "?status=ERFASST")),
    ("fibu_sepa", "Zahlungsläufe im Entwurf", "bi-bank", "fibu_sepa.Zahlungslauf", {"status": "ENTWURF"},
     "fibu_sepa:lauf", ("fibu_sepa:laeufe", "")),
    ("dms", "Dokumente zu prüfen", "bi-file-earmark-check", "dms.Dokument", {"status": "PRUEFEN"},
     "dms:pruefen", ("dms:liste", "?status=PRUEFEN")),
    ("qualitaet", "Abweichungen zum Abschluss", "bi-award", "qualitaet.Abweichung", {"status": "MASSNAHMEN"},
     "qualitaet:abweichung", ("qualitaet:abweichungen", "?status=MASSNAHMEN")),
    ("anlagen", "Investitionen zur Genehmigung", "bi-building-gear", "anlagen.Investition", {"status": "GEPLANT"},
     "anlagen:investition", ("anlagen:investitionen", "?status=GEPLANT")),
]


@login_required
def freigaben(request):
    """Offene Freigaben auf einen Blick – mobil als Karten, je Modul nur mit Freigaberecht sichtbar."""
    from django.apps import apps as django_apps

    gruppen = []
    for modul, titel, icon, modell, filter_, detail, (liste, query) in FREIGABE_QUELLEN:
        if not hat_recht(request.user, modul, "freigeben"):
            continue
        try:
            Modell = django_apps.get_model(modell)
            qs = Modell.objects.filter(**filter_)
            if modell == "wareneingang.WEPosition":
                qs = qs.select_related("wareneingang", "artikel")
            anzahl = qs.count()
            eintraege = [(str(o), reverse(detail, args=[o.pk]) if detail
                          else reverse("wareneingang:detail", args=[o.wareneingang_id])) for o in qs[:10]]
            liste_url = reverse(liste) + query
        except (LookupError, NoReverseMatch):  # Modul nicht installiert
            continue
        gruppen.append({"titel": titel, "icon": icon, "anzahl": anzahl, "eintraege": eintraege, "liste": liste_url})
    # Feature 10: Freigabestufen aus Workflows (für jeden Benutzer, gefiltert nach Zuständigkeit)
    try:
        from apps.workflows import services as wf

        aufgaben = wf.meine_aufgaben(request.user)
        eintraege = [(f"{s.instanz.nummer} – {s.instanz.objekt_text} ({s.name})",
                      reverse("workflows:vorgang", args=[s.instanz_id])) for s in aufgaben[:10]]
        anzahl = aufgaben.count() if len(eintraege) == 10 else len(eintraege)
        if anzahl or gruppen:
            gruppen.insert(0, {"titel": "Workflow-Freigaben", "icon": "bi-diagram-3", "anzahl": anzahl,
                               "eintraege": eintraege, "liste": reverse("workflows:index")})
    except (LookupError, NoReverseMatch, ImportError):  # Modul nicht installiert
        pass
    return render(request, "core/freigaben.html", {
        "gruppen": gruppen, "summe": sum(g["anzahl"] for g in gruppen)})


def gesundheit(request):
    """Healthcheck für Docker/Monitoring – ohne Anmeldung, ohne sensible Angaben.

    HTTP 200 + {"status": "ok"} wenn die Datenbank erreichbar ist, sonst HTTP 503. Der Zustand des Job-Workers
    („worker“: ok / kein Worker aktiv / nicht eingerichtet) ist nur informativ und ändert den HTTP-Status nicht –
    sonst würde Docker die Web-Anwendung neu starten, obwohl nur der Worker fehlt.
    """
    from django.db import connection
    from django.http import JsonResponse
    from django.utils import timezone

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        db_ok = True
    except Exception:  # noqa: BLE001 – Fehlerdetails bewusst nicht ausgeben
        db_ok = False
    worker = "unbekannt"
    if db_ok:
        try:
            from apps.jobs.models import Worker
            from apps.jobs.queue import worker_status

            if worker_status()["ok"]:
                worker = "ok"
            else:
                worker = "kein Worker aktiv" if Worker.objects.exists() else "nicht eingerichtet"
        except Exception:  # noqa: BLE001 – z. B. Migration noch nicht ausgeführt
            worker = "unbekannt"
    antwort = JsonResponse(
        {"status": "ok" if db_ok else "fehler", "datenbank": "ok" if db_ok else "nicht erreichbar",
         "worker": worker, "zeit": timezone.now().isoformat(timespec="seconds")},
        status=200 if db_ok else 503,
    )
    antwort["Cache-Control"] = "no-store"
    return antwort
