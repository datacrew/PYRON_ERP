from django.shortcuts import redirect

from apps.core.permissions import recht_erforderlich


@recht_erforderlich("kalkulation")
def index(request):
    return redirect("dashboard")
