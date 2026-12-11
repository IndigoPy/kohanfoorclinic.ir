# apps/crm/referrers.py
"""تحلیل معرف‌ها. فقط‌خواندنی؛ مدل جدید ندارد."""
from decimal import Decimal

import jdatetime
from django.db.models import Count, DecimalField, IntegerField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.core.templatetags.persian_date import JALALI_MONTHS
from apps.reception.models import Order, Patient, Payment, Referrer

from . import funnel

_DEC = DecimalField(max_digits=14, decimal_places=2)
_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
CATEGORY_LABELS = dict(Referrer.CATEGORY_CHOICES)
KIND_LABELS = {'ref': 'معرف ثبت‌شده', 'pat': 'بیمار معرف', 'txt': 'متن آزاد (قدیمی)'}


def _int(v):
    return int(v or 0)


def money_annotate(qs):
    """sales / paid / orders_n برای هر پرونده، با subquery تا join ضرب‌شدن نداشته باشیم."""
    live = (Order.objects.filter(patient=OuterRef('pk'))
            .exclude(status__in=funnel.EXCLUDED_ORDER).order_by().values('patient'))
    pays = (Payment.objects.filter(order__patient=OuterRef('pk'))
            .exclude(order__status__in=funnel.EXCLUDED_ORDER)
            .order_by().values('order__patient'))
    zero = Value(Decimal('0'), output_field=_DEC)
    return qs.annotate(
        sales=Coalesce(Subquery(live.annotate(s=Sum('total_price')).values('s'),
                                output_field=_DEC), zero),
        paid=Coalesce(Subquery(pays.annotate(s=Sum('amount')).values('s'),
                               output_field=_DEC), zero),
        orders_n=Coalesce(Subquery(live.annotate(c=Count('pk')).values('c'),
                                   output_field=IntegerField()), Value(0)),
    )


def _key(row):
    if row['referrer_person_id']:
        return 'ref', str(row['referrer_person_id'])
    if row['referrer_patient_id']:
        return 'pat', str(row['referrer_patient_id'])
    text = (row['referrer'] or '').strip()
    return ('txt', text) if text else None


# ───────────────────────── جدول کلی ─────────────────────────

def referrer_table(d_from, d_to):
    qs = money_annotate(funnel.cohort(d_from, d_to))
    agg, categories = {}, {}
    totals = {'patients': 0, 'with_ref': 0, 'sales': 0, 'paid': 0, 'ref_sales': 0}

    for r in qs.values('referrer_person_id', 'referrer_patient_id', 'referrer',
                       'has_order', 'has_delivered', 'sales', 'paid'):
        sales, paid = _int(r['sales']), _int(r['paid'])
        totals['patients'] += 1
        totals['sales'] += sales
        totals['paid'] += paid
        key = _key(r)
        if key is None:
            continue
        totals['with_ref'] += 1
        totals['ref_sales'] += sales
        a = agg.setdefault(key, dict(total=0, ordered=0, delivered=0, sales=0, paid=0))
        a['total'] += 1
        a['ordered'] += bool(r['has_order'])
        a['delivered'] += bool(r['has_delivered'])
        a['sales'] += sales
        a['paid'] += paid

    refs = {str(x.pk): x for x in Referrer.objects.filter(
        pk__in=[int(i) for k, i in agg if k == 'ref'])}
    pats = {str(x.pk): x for x in Patient.objects.filter(
        pk__in=[int(i) for k, i in agg if k == 'pat'])}

    rows = []
    for (kind, ident), a in agg.items():
        sub, cat = '', KIND_LABELS[kind]
        if kind == 'ref':
            obj = refs.get(ident)
            name = obj.full_name if obj else f'معرف حذف‌شده ({ident})'
            if obj:
                cat = CATEGORY_LABELS.get(obj.category, obj.category)
                sub = ' · '.join(x for x in (obj.code, obj.workplace) if x)
        elif kind == 'pat':
            obj = pats.get(ident)
            name = obj.full_name if obj else f'بیمار حذف‌شده ({ident})'
            sub = f'پرونده {obj.case_number}' if obj else ''
            cat = 'بیمار'
        else:
            name = ident
        c = categories.setdefault(cat, dict(label=cat, referrers=0, total=0, ordered=0, sales=0))
        c['referrers'] += 1
        c['total'] += a['total']
        c['ordered'] += a['ordered']
        c['sales'] += a['sales']
        rows.append(dict(
            kind=kind, ident=ident, name=name, sub=sub, category=cat, **a,
            rate=round(a['ordered'] * 100 / a['total']) if a['total'] else 0,
            avg=round(a['sales'] / a['ordered']) if a['ordered'] else 0,
            share=round(a['sales'] * 100 / totals['sales']) if totals['sales'] else 0))

    rows.sort(key=lambda r: (-r['sales'], -r['total'], r['name']))
    cats = sorted(categories.values(), key=lambda c: -c['sales'])
    for c in cats:
        c['rate'] = round(c['ordered'] * 100 / c['total']) if c['total'] else 0
    totals['ref_share'] = round(totals['with_ref'] * 100 / totals['patients']) if totals['patients'] else None
    totals['ref_sales_share'] = round(totals['ref_sales'] * 100 / totals['sales']) if totals['sales'] else None
    return {'rows': rows, 'categories': cats, 'totals': totals}


# ───────────────────────── صفحه‌ی یک معرف ─────────────────────────

def _patients_of(kind, ident):
    if kind == 'ref' and ident.isdigit():
        obj = Referrer.objects.filter(pk=int(ident)).first()
        if obj is None:
            return None, None
        return Patient.objects.filter(referrer_person=obj), {
            'kind': kind, 'name': obj.full_name, 'obj': obj,
            'sub': ' · '.join(x for x in (obj.code, obj.get_category_display(),
                                          obj.workplace, obj.phone) if x)}
    if kind == 'pat' and ident.isdigit():
        obj = Patient.objects.filter(pk=int(ident)).first()
        if obj is None:
            return None, None
        return Patient.objects.filter(referrer_patient=obj), {
            'kind': kind, 'name': obj.full_name, 'obj': obj,
            'sub': f'بیمار — پرونده {obj.case_number}'}
    if kind == 'txt' and ident.strip():
        return (Patient.objects.filter(referrer=ident, referrer_person__isnull=True,
                                       referrer_patient__isnull=True),
                {'kind': kind, 'name': ident, 'obj': None, 'sub': 'ثبت‌شده به‌صورت متن آزاد'})
    return None, None


def monthly_series(rows, months=12):
    j = jdatetime.date.fromgregorian(date=timezone.localdate())
    keys, y, m = [], j.year, j.month
    for _ in range(months):
        keys.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    keys.reverse()
    bucket = {k: {'patients': 0, 'sales': 0} for k in keys}
    for r in rows:
        d = r['admission_date']
        if not d:
            continue
        jd = jdatetime.date.fromgregorian(date=d)
        b = bucket.get((jd.year, jd.month))
        if b:
            b['patients'] += 1
            b['sales'] += _int(r['sales'])
    peak = max((b['sales'] for b in bucket.values()), default=0)
    series = []
    for (y, m), b in bucket.items():
        series.append({
            'label': f'{JALALI_MONTHS[m - 1]} {str(y)[2:]}'.translate(_FA),
            'patients': b['patients'], 'sales': b['sales'],
            'pct': max(3, round(b['sales'] * 100 / peak)) if peak and b['sales'] else 0})
    return series


def build_detail(kind, ident):
    base, info = _patients_of(kind, ident)
    if base is None:
        return None
    qs = money_annotate(funnel.annotate_flags(base)).select_related('referrer_person')

    rows = list(qs.values('admission_date', 'has_order', 'has_delivered', 'sales', 'paid'))
    sales = sum(_int(r['sales']) for r in rows)
    paid = sum(_int(r['paid']) for r in rows)
    ordered = sum(bool(r['has_order']) for r in rows)
    kpi = {
        'patients': len(rows), 'ordered': ordered,
        'delivered': sum(bool(r['has_delivered']) for r in rows),
        'sales': sales, 'paid': paid, 'remaining': max(0, sales - paid),
        'rate': round(ordered * 100 / len(rows)) if rows else None,
        'avg': round(sales / ordered) if ordered else 0,
    }

    appts = None
    if info['kind'] in ('ref', 'pat'):
        field = 'referrer_person' if info['kind'] == 'ref' else 'referrer_patient'
        aq = Appointment.objects.filter(**{field: info['obj']})
        appts = {
            'total': aq.count(),
            'pending': aq.filter(patient__isnull=True,
                                 status__in=('scheduled', 'confirmed')).count(),
        }

    return {'info': info, 'kpi': kpi, 'series': monthly_series(rows), 'appts': appts,
            'patients_qs': qs.order_by('-admission_date', '-id')}