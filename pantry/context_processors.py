from django.conf import settings

from . import ai


def pantrypal(request):
    return {'GA_MEASUREMENT_ID': settings.GA_MEASUREMENT_ID, 'AI_ENABLED': ai.enabled()}
