# apps/crm/funnel.py
"""قیف مراجعین. فقط‌خواندنی؛ هیچ نوشتنی انجام نمی‌شود."""
from collections import OrderedDict
from datetime import timedelta

import jdatetime
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.reception.models import Examination, Order, Patient, Payment

_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
EXCLUDED_ORDER = ('draft', 'cancelled')
STUCK_LIMIT = 50

STAGES = [
    ('file', 'ثبت پرونده'),
    ('exam', 'معاینه'),
    ('order', 'ثبت سفارش'),
    ('paid', 'پرداخت'),
    ('delivered', 'تحویل'),
]

_EXAM = Q(has_exam=True)
_ORDER = _EXAM & Q(has_order=True)
_PAID = _ORDER & Q(has_paid=True)
_DELIVERED = _PAID & Q(has_delivered=True)
STAGE_Q = {'file': Q(), 'exam': _EXAM, 'order': _ORDER, 'paid': _PAID, 'delivered': _DELIVERED}

STUCK = OrderedDict([
    ('no_exam', ('بدون معاینه', Q(has_exam=False))),
    ('no_order', ('معاینه‌شده، بدون سفارش', Q(has_exam=True, has_order=False))),
    ('no_pay', ('سفارش‌دار، بدون پرداخت', Q(has_exam=True, has_order=True, has_paid=False))),
    ('not_delivered', ('پرداخت‌شده، هنوز تحویل نشده',
                       Q(has_exam=True, has_order=True, has_paid=True, has_delivered=False))),
])


def fa(n):
    return str(n).translate(_FA)


def _jdate(d):
    return jdatetime.date.fromgregorian(date=d)


def annotate_flags(qs):
    live_orders = Order.objects.filter(patient=OuterRef('pk')).exclude(status__in=EXCLUDED_ORDER)
    return qs.annotate(
        has_exam=Exists(Examination.objects.filter(patient=OuterRef('pk'))),
        has_order=Exists(live_orders),
        has_paid=Exists(Payment.objects.filter(order__patient=OuterRef('pk'))
                        .exclude(order__status__in=EXCLUDED_ORDER)),
        has_delivered=Exists(Order.objects.filter(patient=OuterRef('pk'), status='delivered')),
    )


def cohort(d_from, d_to):
    """پرونده‌های پذیرش‌شده در بازه + پرچم رسیدن به هر مرحله."""
    return annotate_flags(
        Patient.objects.filter(is_active=True, admission_date__range=(d_from, d_to)))


def patient_funnel(qs):
    counts = qs.aggregate(**{key: Count('pk', filter=STAGE_Q[key]) for key, _ in STAGES})
    direct_orders = qs.filter(has_exam=False, has_order=True).count()

    rows, prev = [], None
    top = counts['file']
    for key, label in STAGES:
        n = counts[key]
        rows.append({
            'key': key, 'label': label, 'count': n, 'count_fa': fa(n),
            'pct_total': round(n * 100 / top) if top else 0,
            'step_pct': (round(n * 100 / prev) if prev else None) if key != 'file' else None,
            'lost': (prev - n) if prev is not None else None,
        })
        prev = n
    for r in rows:
        r['pct_total_fa'] = fa(r['pct_total'])
        r['step_pct_fa'] = fa(r['step_pct']) if r['step_pct'] is not None else None
        r['lost_fa'] = fa(r['lost']) if r['lost'] is not None else None
    overall = round(counts['delivered'] * 100 / top) if top else None
    return {'rows': rows, 'total': top, 'direct_orders': direct_orders, 'overall': overall}


def stuck_overview(qs):
    agg = qs.aggregate(**{k: Count('pk', filter=q) for k, (_, q) in STUCK.items()})
    return [{'key': k, 'label': label, 'count': agg[k], 'count_fa': fa(agg[k])}
            for k, (label, _) in STUCK.items()]


def stuck_patients(qs, key):
    if key not in STUCK:
        return []
    return list(qs.filter(STUCK[key][1]).order_by('-admission_date', '-id')[:STUCK_LIMIT])


def referrer_breakdown(qs, limit=10):
    rows = (qs.values('referrer_person__full_name')
            .annotate(total=Count('pk'),
                      ordered=Count('pk', filter=_ORDER),
                      delivered=Count('pk', filter=_DELIVERED))
            .order_by('-total')[:limit])
    out = []
    for r in rows:
        out.append({
            'name': r['referrer_person__full_name'] or 'بدون معرف ثبت‌شده',
            'total': r['total'], 'ordered': r['ordered'], 'delivered': r['delivered'],
            'rate': round(r['ordered'] * 100 / r['total']) if r['total'] else 0,
        })
    return out


def appointment_funnel(d_from, d_to):
    qs = Appointment.objects.filter(
        appointment_type='new', date__range=(_jdate(d_from), _jdate(d_to)))
    a = qs.aggregate(
        total=Count('pk'),
        attended=Count('pk', filter=Q(status__in=('waiting', 'completed'))),
        no_show=Count('pk', filter=Q(status='no_show')),
        canceled=Count('pk', filter=Q(status__in=('canceled', 'rescheduled'))),
        pending=Count('pk', filter=Q(status__in=('scheduled', 'confirmed'))),
    )
    resolved = a['total'] - a['pending']
    a['show_rate'] = round(a['attended'] * 100 / resolved) if resolved else None
    a['no_show_rate'] = round(a['no_show'] * 100 / resolved) if resolved else None
    return a


def build_funnel(d_from, d_to, stuck_key=''):
    qs = cohort(d_from, d_to)
    return {
        'funnel': patient_funnel(qs),
        'stuck': stuck_overview(qs),
        'stuck_key': stuck_key if stuck_key in STUCK else '',
        'stuck_label': STUCK[stuck_key][0] if stuck_key in STUCK else '',
        'stuck_patients': stuck_patients(qs, stuck_key),
        'referrers': referrer_breakdown(qs),
        'appt': appointment_funnel(d_from, d_to),
    }


def default_range(days=90):
    today = timezone.localdate()
    return today - timedelta(days=days), today