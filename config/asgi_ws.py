"""ASGI-Einstieg NUR für WebSockets (/ws/) – optionaler Zusatzprozess neben gunicorn.

Start: ``uvicorn config.asgi_ws:application --host 127.0.0.1 --port 8001 --ws websockets``
(siehe deploy/systemd/erp-ws.service, Compose-Dienst ``ws`` und INSTALLATION.md Abschnitt 19).
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from apps.core.ws import anwendung as application  # noqa: E402

__all__ = ["application"]
