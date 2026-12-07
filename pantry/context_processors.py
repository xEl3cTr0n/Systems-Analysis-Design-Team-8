from django.conf import settings

from . import ai


def pantrypal(request):
    return {'SHARED_DEMO': settings.SHARED_DEMO, 'GA_MEASUREMENT_ID': settings.GA_MEASUREMENT_ID, 'AI_ENABLED': ai.enabled()}
