"""Verwaltung → Oberfläche: eigenes CSS pflegen und ausliefern (UI-Modernisierung, Punkt 3)."""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from . import oberflaeche
from .models import OberflaechenStil
from .permissions import hat_recht, recht_erforderlich


class EigenesCssForm(forms.ModelForm):
    class Meta:
        model = OberflaechenStil
        fields = ["aktiv", "css"]
        widgets = {"css": forms.Textarea(attrs={"rows": 18, "class": "form-control font-monospace",
                                                "spellcheck": "false", "autocapitalize": "off"})}
        help_texts = {"aktiv": "Gilt für alle Benutzer, auch auf der Anmeldeseite."}

    def clean_css(self):
        css = self.cleaned_data["css"].replace("\r\n", "\n")
        fehler = oberflaeche.css_pruefen(css)
        if fehler:
            raise forms.ValidationError(fehler)
        return css


@recht_erforderlich("verwaltung")
def oberflaeche_bearbeiten(request):
    obj = OberflaechenStil.laden()
    darf = hat_recht(request.user, "verwaltung", "aendern")
    form = EigenesCssForm(request.POST or None, instance=obj)
    if not darf:
        for feld in form.fields.values():
            feld.disabled = True
    if request.method == "POST":
        if not darf:
            raise PermissionDenied("Eigenes CSS darf nur ein Administrator (Recht „Verwaltung – Ändern“) pflegen.")
        if form.is_valid():
            stil = form.save(commit=False)
            stil.geaendert_von = request.user
            stil.save()
            oberflaeche.cache_leeren()
            messages.success(request, "Oberfläche gespeichert." + (
                "" if stil.aktiv else " Das eigene CSS ist ausgeschaltet."))
            return redirect("core:oberflaeche")
    return render(request, "core/oberflaeche.html", {
        "form": form, "obj": obj, "darf_aendern": darf, "funktion_aktiv": oberflaeche.funktion_aktiv(),
    })


@require_GET
def eigenes_css(request):
    """Liefert das aktive eigene CSS als Datei. Versionierte Adresse (?v=…) → lange zwischenspeicherbar."""
    css = ""
    if oberflaeche.funktion_aktiv():
        obj = OberflaechenStil.objects.filter(pk=1, aktiv=True).first()
        # beim Ausliefern erneut prüfen (z. B. direkt in der Datenbank geänderte Inhalte)
        if obj and not oberflaeche.css_pruefen(obj.css):
            css = obj.css
    antwort = HttpResponse("/* PYRON ERP – eigenes CSS */\n" + css, content_type="text/css; charset=utf-8")
    antwort["X-Content-Type-Options"] = "nosniff"
    antwort["Cache-Control"] = "public, max-age=31536000, immutable" if request.GET.get("v") else "no-cache"
    return antwort
