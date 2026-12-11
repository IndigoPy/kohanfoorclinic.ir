# apps/crm/reactivation.py
"""مراجعینی که مدتی برنگشته‌اند. فقط‌خواندنی."""
from datetime import timedelta

import jdatetime
from django.db.models import Exists, OuterRef, Subquery
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.reception.models import Examination, Order, Patient

from . import funnel
from .models import FollowUp, PatientEvent

OUTREACH = ('call_out', 'call_no_answer', 'sms_out', 'contact_in_person')
IN_PROGRESS = ('awaiting', 'confirmed', 'manufacturing', 'ready')
SEGMENTS = {
    'delivered': 'مشتری قبلی (تحویل گرفته)',
    'undelivered': 'هرگز تحویل نگرفته',
    'all': 'همه',
}
MAX_ROWS = 500


def _date(dt):
    return timezone.localtime(dt).date() if dt else None


def lapsed_patients(days=180, segment='delivered', tag_id=None, outreach_days=30):
    today = timezone.localdate()
    cutoff = today - timedelta(days=days)
    jtoday = jdatetime.date.fromgregorian(date=today)
    pk = OuterRef('pk')

    qs = (
        Patient.objects.filter(is_active=True, admission_date__lte=cutoff)   # آخرین مراجعه ≥ پذیرش
        .annotate(
            has_future_appt=Exists(Appointment.objects.filter(
                patient=pk, date__gte=jtoday, status__in=('scheduled', 'confirmed', 'waiting'))),
            has_open_fu=Exists(FollowUp.objects.filter(patient=pk, status=FollowUp.STATUS_OPEN)),
            has_active_order=Exists(Order.objects.filter(patient=pk, status__in=IN_PROGRESS)),
            has_recent_outreach=Exists(PatientEvent.objects.filter(
                patient=pk, event_type__in=OUTREACH,
                occurred_at__gte=timezone.now() - timedelta(days=outreach_days))),
            has_delivered=Exists(Order.objects.filter(patient=pk, status='delivered')),
            last_exam=Subquery(Examination.objects.filter(patient=pk)
                               .order_by('-exam_date').values('exam_date')[:1]),
            last_order=Subquery(Order.objects.filter(patient=pk)
                                .exclude(status__in=funnel.EXCLUDED_ORDER)
                                .order_by('-order_date').values('order_date')[:1]),
        )
        .filter(has_future_appt=False, has_open_fu=False,
                has_active_order=False, has_recent_outreach=False)
        .prefetch_related('crm_tags__tag')
    )
    if segment == 'delivered':
        qs = qs.filter(has_delivered=True)
    elif segment == 'undelivered':
        qs = qs.filter(has_delivered=False)
    if tag_id:
        qs = qs.filter(crm_tags__tag_id=tag_id)

    rows = []
    for p in qs.distinct():
        last = max(d for d in (p.admission_date, _date(p.last_exam), _date(p.last_order)) if d)
        if last > cutoff:
            continue
        p.last_visit = last
        p.idle_days = (today - last).days
        rows.append(p)
    rows.sort(key=lambda p: (p.idle_days, p.pk))      # تازه‌ترین ریزش‌ها اول
    return rows[:MAX_ROWS]