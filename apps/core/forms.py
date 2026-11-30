from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .models import GruppenProfil, LdapGruppenZuordnung, Rolle, dn_normalisieren


class BootstrapMixin:
    """Setzt Bootstrap-Klassen, deutsches Zahlenformat, HTML5-Datumsfelder und Feldhilfen.

    ``feldhilfen`` ({Feldname: Text}) ergänzt kurze Hilfetexte ohne Modelländerung (keine Migration). Jeder
    Hilfetext wird unter dem Feld angezeigt (``generic/_formfelder.html``) und zusätzlich als Tooltip (``title``)
    gesetzt – so ist er auch in Positionstabellen sichtbar, die keine Hilfezeile darstellen.
    """

    feldhilfen = {}

    def _bootstrap(self):
        for name, feld in self.fields.items():
            if not feld.help_text and name in self.feldhilfen:
                feld.help_text = self.feldhilfen[name]
            # Django-Standard-Leerauswahl „---------“ durch deutschen Text ersetzen
            if isinstance(feld, forms.ModelChoiceField) and feld.empty_label == "---------":
                feld.empty_label = "– bitte wählen –"
            elif isinstance(feld, forms.ChoiceField) and not isinstance(feld, forms.ModelChoiceField):
                auswahl = list(feld.choices)
                if any(wert == "" and text == "---------" for wert, text in auswahl):
                    feld.choices = [(wert, "– bitte wählen –" if wert == "" and text == "---------" else text)
                                    for wert, text in auswahl]
            w = feld.widget
            if isinstance(feld, (forms.DecimalField, forms.FloatField)):
                feld.localize = True
                w.is_localized = True
                if isinstance(w, forms.NumberInput):
                    feld.widget = w = forms.TextInput(attrs=w.attrs)
                    w.is_localized = True
                w.attrs.setdefault("inputmode", "decimal")
            if isinstance(feld, forms.DateField) and not isinstance(feld, forms.DateTimeField):
                feld.widget = w = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
            if isinstance(w, (forms.CheckboxInput,)):
                w.attrs["class"] = "form-check-input"
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs["class"] = "form-select form-select-sm"
            else:
                w.attrs["class"] = "form-control form-control-sm"
            if feld.help_text and not w.is_hidden:
                w.attrs.setdefault("title", str(feld.help_text))


class ErpModelForm(BootstrapMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class ErpForm(BootstrapMixin, forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


User = get_user_model()


class BenutzerForm(ErpModelForm):
    feldhilfen = {
        'username': 'Anmeldename; bei LDAP-Anmeldung der Benutzername aus dem Verzeichnis.',
        'email': 'Für Benachrichtigungen und den Versand von Belegen.',
        'is_active': 'Gesperrte Benutzer können sich nicht mehr anmelden; ihre Daten bleiben erhalten.',
        'is_superuser': 'Hat in allen aktiven Modulen alle Rechte – nur für Administratoren.',
    }

    passwort = forms.CharField(
        label="Neues Passwort", required=False, widget=forms.PasswordInput(render_value=False),
        help_text="Leer lassen, um das Passwort nicht zu ändern.",
    )
    gruppen = forms.ModelMultipleChoiceField(
        label="Gruppen (Berechtigungsprofile)", queryset=Rolle.objects.all(), required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Mehrfachauswahl möglich – die Rechte aller gewählten Gruppen addieren sich.",
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active", "is_superuser"]
        labels = {"is_superuser": "Systemadministrator (alle Rechte)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppen"].widget.attrs["class"] = "list-unstyled"
        from .ldap_sync import ist_ldap_benutzer

        self.ist_ldap = ist_ldap_benutzer(self.instance)
        if self.instance.pk:
            self.fields["gruppen"].initial = self.instance.groups.all()
        else:
            self.fields["passwort"].required = True
        if self.ist_ldap:
            # LDAP-Benutzer melden sich nur über das Verzeichnis an – kein lokales Passwort (unusable password)
            del self.fields["passwort"]
            for feld in ("first_name", "last_name", "email"):
                self.fields[feld].help_text = "Wird bei jeder Anmeldung aus LDAP/AD überschrieben."
            self.fields["gruppen"].help_text = ("Gruppen aus dem LDAP-Gruppenmapping werden bei jeder Anmeldung "
                                                "gesetzt; hier manuell vergebene Gruppen bleiben erhalten.")

    def clean_passwort(self):
        pw = self.cleaned_data.get("passwort")
        if pw:
            validate_password(pw, self.instance)
        return pw

    def save(self, commit=True):
        user = super().save(commit=False)
        if not self.ist_ldap and self.cleaned_data.get("passwort"):
            user.set_password(self.cleaned_data["passwort"])
        user.save()
        user.groups.set(self.cleaned_data["gruppen"])
        return user


class RolleForm(ErpModelForm):
    """Gruppe (Berechtigungsprofil): Name aus ``auth.Group``, Beschreibung aus ``GruppenProfil``."""

    beschreibung = forms.CharField(label="Beschreibung", required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                   help_text="Wofür ist das Profil gedacht? Erscheint in der Gruppenliste.")

    class Meta:
        model = Rolle
        fields = ["name"]
        labels = {"name": "Name der Gruppe"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["beschreibung"].initial = self.instance.beschreibung

    def save(self, commit=True):
        gruppe = super().save(commit=True)
        profil, _ = GruppenProfil.objects.get_or_create(gruppe=gruppe)
        profil.beschreibung = self.cleaned_data.get("beschreibung", "")
        profil.save()
        return gruppe


class LdapZuordnungForm(ErpModelForm):
    """Zuordnung LDAP-/AD-Gruppe (DN) → ERP-Gruppe."""

    class Meta:
        model = LdapGruppenZuordnung
        fields = ["ldap_gruppe", "gruppe", "aktiv", "bemerkung"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppe"].queryset = Rolle.objects.order_by("name")
        self.fields["gruppe"].help_text = "Berechtigungsprofil, das Mitglieder der LDAP-Gruppe erhalten."
        self.fields["ldap_gruppe"].widget.attrs["placeholder"] = "CN=ERP-Einkauf,OU=Gruppen,DC=firma,DC=local"

    def clean_ldap_gruppe(self):
        dn = dn_normalisieren(self.cleaned_data.get("ldap_gruppe", ""))
        if not dn or "=" not in dn:
            raise forms.ValidationError("Bitte den vollständigen DN der Gruppe angeben, z. B. "
                                        "CN=ERP-Einkauf,OU=Gruppen,DC=firma,DC=local.")
        return dn

    def clean(self):
        daten = super().clean()
        dn, gruppe = daten.get("ldap_gruppe"), daten.get("gruppe")
        if dn and gruppe and LdapGruppenZuordnung.objects.filter(ldap_gruppe=dn, gruppe=gruppe) \
                .exclude(pk=self.instance.pk).exists():
            self.add_error("ldap_gruppe", "Diese LDAP-Gruppe ist der gewählten ERP-Gruppe bereits zugeordnet.")
        return daten
