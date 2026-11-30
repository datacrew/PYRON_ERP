"""LDAP-/Active-Directory-Anmeldung (Feature 4) – Einstellungen aus Umgebungsvariablen.

Komplett optional: Ohne ``ERP_LDAP_AKTIV=1`` liefert ``ldap_einstellungen()`` nur ``ERP_LDAP_AKTIV = False``
und die unveränderte Backend-Liste (nur lokale Anmeldung) – das System verhält sich exakt wie bisher und
``python-ldap`` wird nicht einmal importiert.

Backend-Reihenfolge bei aktivem LDAP: zuerst ``ModelBackend`` (lokale Service-/Notfall-Admins, kein
Netzwerkzugriff), danach ``ErpLdapBackend``. Ein LDAP-Ausfall kann die lokale Anmeldung so nie blockieren;
für LDAP-Benutzer begrenzt ein kurzes Timeout (Standard 5 s) die Wartezeit.
"""
from pathlib import Path

LOKAL = "django.contrib.auth.backends.ModelBackend"
LDAP = "apps.core.ldap_backend.ErpLdapBackend"

GRUPPEN_TYPEN = ("memberof", "ad", "groupofnames", "groupofuniquenames", "posix")
GRUPPEN_MODI = ("ergaenzen", "strikt")
# Neben allen Benutzerattributen ausdrücklich angefordert: memberOf (bei OpenLDAP operational) und die
# Sperrkennzeichen (pwdAccountLockedTime: OpenLDAP ppolicy, nsAccountLock: 389-DS/FreeIPA).
# userAccountControl (AD) gehört zu „*".
ATTRLISTE = ["*", "memberOf", "pwdAccountLockedTime", "nsAccountLock"]


def _bool(env, name, standard=False):
    wert = env.get(name)
    if wert is None or wert.strip() == "":
        return standard
    return wert.strip().lower() in ("1", "true", "ja", "yes", "on")


def _wert(env, name, standard=""):
    """Wert aus NAME oder – für Docker-/systemd-Secrets – aus der Datei in NAME_FILE."""
    datei = env.get(f"{name}_FILE")
    if datei and Path(datei).is_file():
        return Path(datei).read_text(encoding="utf-8").strip()
    return env.get(name, standard).strip()


def ldap_einstellungen(env):
    """Erzeugt die Django-Einstellungen (``AUTHENTICATION_BACKENDS``, ``AUTH_LDAP_*``, ``ERP_LDAP_*``)."""
    aktiv = _bool(env, "ERP_LDAP_AKTIV")
    if not aktiv:
        return {"ERP_LDAP_AKTIV": False, "AUTHENTICATION_BACKENDS": [LOKAL]}

    from django.core.exceptions import ImproperlyConfigured

    try:
        import ldap
        from django_auth_ldap.config import (GroupOfNamesType, GroupOfUniqueNamesType, LDAPSearch,
                                             NestedActiveDirectoryGroupType, PosixGroupType)
    except ImportError as e:  # pragma: no cover – nur bei fehlender Installation
        raise ImproperlyConfigured(
            "ERP_LDAP_AKTIV=1, aber django-auth-ldap/python-ldap ist nicht installiert "
            "(pip install -r requirements.txt; Systempakete libldap2-dev libsasl2-dev).") from e

    uri = _wert(env, "ERP_LDAP_SERVER_URI")
    if not uri:
        raise ImproperlyConfigured("ERP_LDAP_AKTIV=1 erfordert ERP_LDAP_SERVER_URI (z. B. ldaps://dc1.firma.local).")
    timeout = int(_wert(env, "ERP_LDAP_TIMEOUT") or 5)
    zert_pruefen = _bool(env, "ERP_LDAP_ZERTIFIKAT_PRUEFEN", True)
    ca_datei = _wert(env, "ERP_LDAP_CA_DATEI")

    # Verbindungsoptionen: Reihenfolge wichtig – OPT_X_TLS_NEWCTX muss als letzte TLS-Option gesetzt werden.
    optionen = {
        ldap.OPT_NETWORK_TIMEOUT: timeout,
        ldap.OPT_TIMEOUT: timeout,
        ldap.OPT_REFERRALS: 0,  # AD: Referrals nicht verfolgen (sonst Hänger bei Suchen auf Domänenebene)
        ldap.OPT_PROTOCOL_VERSION: 3,
        ldap.OPT_X_TLS_REQUIRE_CERT: ldap.OPT_X_TLS_DEMAND if zert_pruefen else ldap.OPT_X_TLS_NEVER,
    }
    if ca_datei:
        optionen[ldap.OPT_X_TLS_CACERTFILE] = ca_datei
    optionen[ldap.OPT_X_TLS_NEWCTX] = 0

    attr = {
        "first_name": _wert(env, "ERP_LDAP_ATTR_VORNAME", "givenName"),
        "last_name": _wert(env, "ERP_LDAP_ATTR_NACHNAME", "sn"),
        "email": _wert(env, "ERP_LDAP_ATTR_EMAIL", "mail"),
    }
    einstellungen = {
        "ERP_LDAP_AKTIV": True,
        "AUTHENTICATION_BACKENDS": [LOKAL, LDAP],
        "AUTH_LDAP_SERVER_URI": uri,
        "AUTH_LDAP_BIND_DN": _wert(env, "ERP_LDAP_BIND_DN"),
        "AUTH_LDAP_BIND_PASSWORD": _wert(env, "ERP_LDAP_BIND_PASSWORT"),
        "AUTH_LDAP_START_TLS": _bool(env, "ERP_LDAP_STARTTLS"),
        "AUTH_LDAP_CONNECTION_OPTIONS": optionen,
        "AUTH_LDAP_USER_ATTR_MAP": {feld: a for feld, a in attr.items() if a},
        "AUTH_LDAP_USER_ATTRLIST": ATTRLISTE,
        "AUTH_LDAP_ALWAYS_UPDATE_USER": True,
        "AUTH_LDAP_CACHE_TIMEOUT": 0,  # Gruppen bei jeder Anmeldung frisch lesen
        "AUTH_LDAP_FIND_GROUP_PERMS": False,  # Rechte kommen ausschließlich aus dem ERP-Gruppenmapping
        "AUTH_LDAP_MIRROR_GROUPS": False,
        "ERP_LDAP_TIMEOUT": timeout,
        "ERP_LDAP_ZERTIFIKAT_PRUEFEN": zert_pruefen,
        "ERP_LDAP_GRUPPEN_MODUS": (_wert(env, "ERP_LDAP_GRUPPEN_MODUS") or "ergaenzen").lower(),
        "ERP_LDAP_GRUPPEN_TYP": (_wert(env, "ERP_LDAP_GRUPPEN_TYP") or "memberof").lower(),
        "ERP_LDAP_PFLICHTGRUPPE": _wert(env, "ERP_LDAP_PFLICHTGRUPPE"),
        "ERP_LDAP_LOKALE_UEBERNEHMEN": _bool(env, "ERP_LDAP_LOKALE_UEBERNEHMEN"),
        "ERP_LDAP_BENUTZERNAME_KLEIN": _bool(env, "ERP_LDAP_BENUTZERNAME_KLEIN", True),
    }
    if einstellungen["ERP_LDAP_GRUPPEN_MODUS"] not in GRUPPEN_MODI:
        raise ImproperlyConfigured(f"ERP_LDAP_GRUPPEN_MODUS muss eines von {', '.join(GRUPPEN_MODI)} sein.")
    typ = einstellungen["ERP_LDAP_GRUPPEN_TYP"]
    if typ not in GRUPPEN_TYPEN:
        raise ImproperlyConfigured(f"ERP_LDAP_GRUPPEN_TYP muss eines von {', '.join(GRUPPEN_TYPEN)} sein.")

    vorlage = _wert(env, "ERP_LDAP_BENUTZER_DN_VORLAGE")  # direkter Bind ohne Suche, z. B. uid=%(user)s,ou=…
    if vorlage:
        einstellungen["AUTH_LDAP_USER_DN_TEMPLATE"] = vorlage
    else:
        basis = _wert(env, "ERP_LDAP_BENUTZER_SUCHBASIS")
        if not basis:
            raise ImproperlyConfigured("ERP_LDAP_BENUTZER_SUCHBASIS (oder ERP_LDAP_BENUTZER_DN_VORLAGE) fehlt.")
        filt = _wert(env, "ERP_LDAP_BENUTZER_FILTER") or "(sAMAccountName=%(user)s)"
        einstellungen["AUTH_LDAP_USER_SEARCH"] = LDAPSearch(basis, ldap.SCOPE_SUBTREE, filt, ATTRLISTE)

    if typ != "memberof":
        gbasis = _wert(env, "ERP_LDAP_GRUPPEN_SUCHBASIS")
        if not gbasis:
            raise ImproperlyConfigured(f"ERP_LDAP_GRUPPEN_TYP={typ} erfordert ERP_LDAP_GRUPPEN_SUCHBASIS.")
        klassen = {"ad": ("(objectClass=group)", NestedActiveDirectoryGroupType),
                   "groupofnames": ("(objectClass=groupOfNames)", GroupOfNamesType),
                   "groupofuniquenames": ("(objectClass=groupOfUniqueNames)", GroupOfUniqueNamesType),
                   "posix": ("(objectClass=posixGroup)", PosixGroupType)}
        standard_filter, klasse = klassen[typ]
        einstellungen["AUTH_LDAP_GROUP_SEARCH"] = LDAPSearch(
            gbasis, ldap.SCOPE_SUBTREE, _wert(env, "ERP_LDAP_GRUPPEN_FILTER") or standard_filter)
        einstellungen["AUTH_LDAP_GROUP_TYPE"] = klasse()
    return einstellungen
