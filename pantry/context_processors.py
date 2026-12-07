from django.conf import settings


def pantrypal(request):
    return {'GA_MEASUREMENT_ID': settings.GA_MEASUREMENT_ID}
