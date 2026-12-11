from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

from apps.appointments.models import Appointment
from apps.core.decorators import group_required

from ..messaging import render_for_appointment
from ..models import MessageTemplate

ACCESS_GROUPS = ('Reception', 'Examiner')


@login_required
@group_required(*ACCESS_GROUPS)
@require_GET
def sms_templates(request):
    """قالب‌های فعال، با متغیرهای جایگذاری‌شده برای یک نوبت."""
    appt = get_object_or_404(
        Appointment.objects.select_related('patient'), pk=request.GET.get('appointment') or 0)
    return JsonResponse({'templates': [
        {'id': t.pk, 'title': t.title, 'text': render_for_appointment(t.body, appt)}
        for t in MessageTemplate.objects.filter(is_active=True)
    ]})