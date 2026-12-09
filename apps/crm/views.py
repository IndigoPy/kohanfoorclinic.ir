# apps/crm/views.py
from datetime import timedelta

import jdatetime
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required, user_in_groups
from apps.reception.models import Patient
from apps.reception.utils import normalize_digits

from .models import (
    CATEGORY_LABELS, MANUAL_EVENT_TYPES, PatientEvent,
)
from .services import log_event

ACCESS_GROUPS = ('Reception', 'Examiner')
PAGE_SIZE = 30


def _parse_occurred_at(date_raw, time_raw):
    """تاریخ شمسی + ساعت اختیاری -> datetime آگاه. خالی = همین الان. نامعتبر = None."""
    date_raw = normalize_digits(date_raw).strip().replace('-', '/')
    time_raw = normalize_digits(time_raw).strip()
    now = timezone.localtime()
    if not date_raw and not time_raw:
        return now
    try:
        if date_raw:
            y, m, d = map(int, date_raw.split('/'))
        else:
            j = jdatetime.date.fromgregorian(date=now.date())
            y, m, d = j.year, j.month, j.day
        if time_raw:
            hh, mm = map(int, time_raw.split(':')[:2])
        else:
            hh, mm = now.hour, now.minute
        naive = jdatetime.datetime(y, m, d, hh, mm).togregorian()
    except (ValueError, TypeError):
        return None
    return timezone.make_aware(naive)


def _is_manager(user):
    return user_in_groups(user, 'Examiner')


@login_required
@group_required(*ACCESS_GROUPS)
def patient_timeline(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)
    category = request.GET.get('category', 'all')

    qs = PatientEvent.objects.filter(patient=patient).select_related('created_by')
    if category in CATEGORY_LABELS:
        qs = qs.filter(category=category)
    else:
        category = 'all'
        qs = qs.exclude(category='finance')      # رویداد مالی: فقط در تب مالی / فیلتر «مالی»

    page_obj = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    manager = _is_manager(request.user)
    for e in page_obj:
        e.can_delete = e.is_manual and (manager or e.created_by_id == request.user.id)

    html = render_to_string('crm/partials/timeline_items.html',
                            {'events': page_obj}, request=request)
    return JsonResponse({
        'html': html,
        'has_next': page_obj.has_next(),
        'next_page': page_obj.next_page_number() if page_obj.has_next() else None,
        'total': page_obj.paginator.count,
    })


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def add_event(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)

    event_type = request.POST.get('event_type', '')
    if event_type not in MANUAL_EVENT_TYPES:
        return JsonResponse({'ok': False, 'error': 'نوع رویداد معتبر نیست.'}, status=400)

    description = request.POST.get('description', '').strip()[:2000]
    if event_type == 'note' and not description:
        return JsonResponse({'ok': False, 'error': 'متن یادداشت را بنویسید.'}, status=400)

    occurred_at = _parse_occurred_at(request.POST.get('occurred_date', ''),
                                     request.POST.get('occurred_time', ''))
    if occurred_at is None:
        return JsonResponse({'ok': False, 'error': 'تاریخ یا ساعت معتبر نیست (مثال: 1405/04/30 و 14:30).'},
                            status=400)
    if occurred_at > timezone.now() + timedelta(minutes=5):
        return JsonResponse({'ok': False, 'error': 'زمان رویداد نمی‌تواند در آینده باشد.'}, status=400)

    spoke_with = request.POST.get('spoke_with', '')
    if spoke_with not in dict(PatientEvent.SPOKE_WITH_CHOICES):
        spoke_with = ''

    try:
        event = log_event(
            event_type=event_type, patient=patient, description=description,
            user=request.user, occurred_at=occurred_at,
            source=PatientEvent.SOURCE_MANUAL,
            contact_phone=request.POST.get('contact_phone', '')[:20],
            spoke_with=spoke_with, raise_errors=True,
        )
    except Exception:
        return JsonResponse({'ok': False, 'error': 'ثبت رویداد ناموفق بود.'}, status=500)

    return JsonResponse({'ok': True, 'id': event.id})


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def delete_event(request, event_id):
    event = get_object_or_404(PatientEvent, id=event_id)
    if not event.is_manual:
        return JsonResponse({'ok': False, 'error': 'رویدادهای خودکار قابل حذف نیستند.'}, status=403)
    if not (_is_manager(request.user) or event.created_by_id == request.user.id):
        return JsonResponse({'ok': False, 'error': 'فقط ثبت‌کننده یا مدیر می‌تواند حذف کند.'}, status=403)
    event.delete()
    return JsonResponse({'ok': True})
