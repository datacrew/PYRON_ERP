from django import forms

from apps.core.forms import ErpForm, ErpModelForm

from .models import Postfach

GEHEIM_FELDER = ("passwort", "imap_passwort", "client_secret")


class PostfachForm(ErpModelForm):
    """Geheimnisse werden nie zurück ins Formular geschrieben: leeres Feld = gespeicherten Wert behalten."""

    geheimnisse_loeschen = forms.BooleanField(label="Gespeicherte Passwörter/Secrets löschen", required=False)

    class Meta:
        model = Postfach
        fields = ["name", "mandant", "anbindung", "aktiv", "fuer_versand", "fuer_empfang", "standard",
                  "absender_adresse", "absender_name", "antwort_an", "bcc_kopie",
                  "smtp_host", "smtp_port", "smtp_sicherheit", "benutzer", "passwort",
                  "imap_host", "imap_port", "imap_sicherheit", "imap_benutzer", "imap_passwort",
                  "tenant_id", "client_id", "client_secret", "graph_postfach", "geheimnis_env",
                  "ordner", "zielordner", "fehlerordner", "empfang_art", "absender_filter", "max_mails", "timeout"]
        widgets = {f: forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"})
                   for f in GEHEIM_FELDER}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.dms.models import Dokumentart

        self.fields["empfang_art"] = forms.ChoiceField(label="Dokumentart der Anhänge", choices=Dokumentart.choices,
                                                       initial="ER")
        for f in GEHEIM_FELDER:
            gesetzt = bool(self.instance.pk and getattr(self.instance, f))
            self.fields[f].required = False
            self.fields[f].help_text = ("Gespeichert – leer lassen, um den Wert zu behalten." if gesetzt
                                        else "Wird verschlüsselt gespeichert.")
        self._bootstrap()
        self._alt = {f: getattr(self.instance, f) for f in GEHEIM_FELDER} if self.instance.pk else {}

    def clean(self):
        daten = super().clean()
        for f in GEHEIM_FELDER:
            if not daten.get(f):
                daten[f] = "" if daten.get("geheimnisse_loeschen") else self._alt.get(f, "")
                setattr(self.instance, f, daten[f])
        return daten


class TestForm(ErpForm):
    testmail_an = forms.EmailField(label="Testmail senden an", required=False,
                                   help_text="Optional – prüft den tatsächlichen Versand (bei M365: Mail.Send).")
