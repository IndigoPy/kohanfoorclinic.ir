# apps/crm/selectors.py
"""کوئری‌های فقط‌خواندنی داشبورد CRM. هیچ نوشتنی اینجا انجام نمی‌شود."""
from datetime import timedelta

import jdatetime
from django.db.models import Count, DecimalField, F, Max, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.reception.models import Examination, Order, Patient

from . import rules, satisfaction
from .models import FollowUp, PatientEvent

_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
LIST_SIZE = 8
REPLY_EVENTS = ('call_out', 'call_no_answer', 'call_in', 'sms_out', 'contact_in_person')


def _j(d):
    return jdatetime.date.fromgregorian(date=d)


def followup_summary(user, today):
    open_qs = FollowUp.objects.filter(status=FollowUp.STATUS_OPEN)
    mine = Q(assigned_to=user) | Q(assigned_to__isnull=True)
    return open_qs.aggregate(
        overdue=Count('pk', filter=Q(due_date__lt=today)),
        today=Count('pk', filter=Q(due_date=today)),
        mine_due=Count('pk', filter=Q(due_date__lte=today) & mine),
        unassigned=Count('pk', filter=Q(assigned_to__isnull=True)),
        total=Count('pk'),
    )


def due_followups(today):
    return list(
        FollowUp.objects
        .filter(status=FollowUp.STATUS_OPEN, due_date__lte=today)
        .select_related('patient', 'assigned_to')
        .order_by('due_date', 'priority', 'id')[:LIST_SIZE]
    )


def missed_calls(now, days=3):
    """تماس بی‌پاسخ ورودی که بعدش هیچ تماس/پیامکی با همان مراجع ثبت نشده."""
    since = now - timedelta(days=days)
    missed = list(
        PatientEvent.objects
        .filter(event_type='call_missed', occurred_at__gte=since, patient__isnull=False)
        .select_related('patient').order_by('-occurred_at')[:100]
    )
    if not missed:
        return []
    ids = {e.patient_id for e in missed}
    last_reply = {
        r['patient_id']: r['last'] for r in
        PatientEvent.objects
        .filter(patient_id__in=ids, occurred_at__gte=since, event_type__in=REPLY_EVENTS)
        .values('patient_id').annotate(last=Max('occurred_at'))
    }
    out, seen = [], set()
    for e in missed:
        if e.patient_id in seen:
            continue
        seen.add(e.patient_id)
        reply = last_reply.get(e.patient_id)
        if reply and reply > e.occurred_at:
            continue
        out.append(e)
    return out[:LIST_SIZE]


def exams_without_order(now):
    """معاینه‌ی دارای تجویز در بازه‌ی lookback که هنوز سفارشی ندارد."""
    qs = (
        Examination.objects
        .filter(exam_date__gte=now - timedelta(days=rules.lookback_days()),
                exam_date__lte=now - timedelta(days=1))
        .exclude(prescription_services__isnull=True)
        .select_related('patient').order_by('-exam_date')[:60]
    )
    out = []
    for exam in qs:
        if exam.prescription_services and not rules.exam_has_order(exam):
            exam.days_ago = (now - exam.exam_date).days
            out.append(exam)
        if len(out) >= LIST_SIZE:
            break
    return out


def ready_orders(now):
    orders = list(
        Order.objects.filter(status='ready')
        .select_related('patient').order_by('updated_at')[:LIST_SIZE]
    )
    for o in orders:
        o.waiting_days = (now - o.updated_at).days
    return orders, Order.objects.filter(status='ready').count()


def unpaid_orders():
    qs = (
        Order.objects.filter(status='delivered', total_price__gt=0)
        .annotate(paid=Coalesce(
            Sum('payments__amount'), Value(0),
            output_field=DecimalField(max_digits=14, decimal_places=2)))
        .filter(total_price__gt=F('paid'))
        .annotate(remaining=F('total_price') - F('paid'))
    )
    total = qs.aggregate(t=Sum('remaining'))['t'] or 0
    rows = list(qs.select_related('patient').order_by('delivered_at')[:LIST_SIZE])
    return rows, int(total), qs.count()


def appointment_overview(today):
    jtoday = _j(today)
    jtomorrow = jtoday + timedelta(days=1)

    today_stats = Appointment.objects.filter(date=jtoday).aggregate(
        total=Count('pk'),
        waiting=Count('pk', filter=Q(status='waiting')),
        completed=Count('pk', filter=Q(status='completed')),
        no_show=Count('pk', filter=Q(status='no_show')),
        canceled=Count('pk', filter=Q(status='canceled')),
    )
    no_show_week = Appointment.objects.filter(
        status='no_show', date__gte=jtoday - timedelta(days=7), date__lte=jtoday).count()

    tomorrow = list(
        Appointment.objects.filter(date=jtomorrow, status__in=['scheduled', 'confirmed'])
        .select_related('patient').order_by('start_time')
    )
    no_reminder = [
        a for a in tomorrow
        if not (a.extra_data or {}).get('reminder_sms_sent')
    ]
    return {
        'today': today_stats,
        'no_show_week': no_show_week,
        'tomorrow_total': len(tomorrow),
        'tomorrow_no_reminder': no_reminder[:LIST_SIZE],
        'tomorrow_no_reminder_count': len(no_reminder),
    }


def activity_chart(now, days=14):
    since = (now - timedelta(days=days - 1)).date()
    rows = (
        PatientEvent.objects
        .filter(category__in=('call', 'sms'), occurred_at__date__gte=since)
        .annotate(d=TruncDate('occurred_at')).values('d').annotate(c=Count('id'))
    )
    by_day = {r['d']: r['c'] for r in rows}
    today = timezone.localdate()
    series = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        j = _j(d)
        series.append({'label': f'{j.month}/{j.day}'.translate(_FA),
                       'count': by_day.get(d, 0)})
    peak = max((s['count'] for s in series), default=0) or 1
    for s in series:
        s['pct'] = max(4, round(s['count'] * 100 / peak)) if s['count'] else 0
        s['count_fa'] = str(s['count']).translate(_FA)
    return series


def _label(first, last, username):
    return (f'{first or ""} {last or ""}').strip() or username or '—'


def team_performance(now, days=30):
    since = now - timedelta(days=days)
    rows = {}

    done = (FollowUp.objects
            .filter(status=FollowUp.STATUS_DONE, completed_at__gte=since, completed_by__isnull=False)
            .values('completed_by', 'completed_by__first_name',
                    'completed_by__last_name', 'completed_by__username')
            .annotate(c=Count('id')))
    for r in done:
        row = rows.setdefault(r['completed_by'], {
            'name': _label(r['completed_by__first_name'], r['completed_by__last_name'],
                           r['completed_by__username']), 'done': 0, 'contacts': 0})
        row['done'] = r['c']

    contacts = (PatientEvent.objects
                .filter(source=PatientEvent.SOURCE_MANUAL, occurred_at__gte=since,
                        created_by__isnull=False, category__in=('call', 'sms', 'note'))
                .values('created_by', 'created_by__first_name',
                        'created_by__last_name', 'created_by__username')
                .annotate(c=Count('id')))
    for r in contacts:
        row = rows.setdefault(r['created_by'], {
            'name': _label(r['created_by__first_name'], r['created_by__last_name'],
                           r['created_by__username']), 'done': 0, 'contacts': 0})
        row['contacts'] = r['c']

    return sorted(rows.values(), key=lambda r: -(r['done'] + r['contacts']))


def followup_health(now, days=30):
    since = now - timedelta(days=days)
    stats = FollowUp.objects.aggregate(
        created=Count('pk', filter=Q(created_at__gte=since)),
        done=Count('pk', filter=Q(status=FollowUp.STATUS_DONE, completed_at__gte=since)),
        cancelled=Count('pk', filter=Q(status=FollowUp.STATUS_CANCELLED, completed_at__gte=since)),
    )
    closed = stats['done'] + stats['cancelled']
    stats['rate'] = round(stats['done'] * 100 / closed) if closed else None
    return stats


def new_patients_this_month(today):
    j = _j(today)
    start = jdatetime.date(j.year, j.month, 1).togregorian()
    return Patient.objects.filter(created_at__date__gte=start).count()


def build_dashboard(user):
    now = timezone.now()
    today = timezone.localdate()
    sat = satisfaction.summary()
    ready, ready_total = ready_orders(now)
    unpaid, unpaid_sum, unpaid_count = unpaid_orders()
    return {
        'fu': followup_summary(user, today),
        'due_followups': due_followups(today),
        'missed_calls': missed_calls(now),
        'exams_no_order': exams_without_order(now),
        'ready_orders': ready, 'ready_total': ready_total,
        'unpaid_orders': unpaid, 'unpaid_sum': unpaid_sum, 'unpaid_count': unpaid_count,
        'appt': appointment_overview(today),
        'chart': activity_chart(now),
        'team': team_performance(now),
        'health': followup_health(now),
        'review_count': PatientEvent.objects.filter(needs_review=True).count(),
        'new_patients': new_patients_this_month(today),
        'sat': sat,
    }