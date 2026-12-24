# reception/views/report_views
# reception/views/report_views
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from apps.core.decorators import group_required

from ..models.orders import Payment, PaymentMethod
from ..models.visit import VisitFee
from ..utils import parse_jalali_date, to_persian_date_str


@login_required
@group_required('Reception', 'Examiner')
def cash_report(request):
    today = timezone.localdate()
    raw_from = request.GET.get('from', '').strip()
    raw_to = request.GET.get('to', '').strip()
    d_from = parse_jalali_date(raw_from) if raw_from else today
    d_to = parse_jalali_date(raw_to) if raw_to else today
    if not d_from or not d_to or d_from > d_to:
        messages.error(request, 'بازه‌ی تاریخ معتبر نیست (مثال: 1405/04/30).')
        d_from = d_to = today

    rows = []
    payments = (Payment.objects.filter(paid_at__date__range=(d_from, d_to))
                .select_related('order__patient', 'account', 'received_by'))
    for p in payments:
        rows.append({'time': p.paid_at, 'patient': p.order.patient,
                     'kind': f'سفارش #{p.order_id}', 'amount': p.amount,
                     'method': p.method, 'account': p.account,
                     'user': p.received_by})

    fees = (VisitFee.objects.filter(status=VisitFee.STATUS_PAID,
                                    paid_at__date__range=(d_from, d_to))
            .select_related('patient', 'account', 'received_by'))
    for f in fees:
        rows.append({'time': f.paid_at, 'patient': f.patient,
                     'kind': 'حق ویزیت', 'amount': f.amount,
                     'method': f.method, 'account': f.account,
                     'user': f.received_by})
    rows.sort(key=lambda r: r['time'])

    labels = dict(PaymentMethod.choices)
    groups = {}
    total = insurance = Decimal('0')
    for r in rows:
        r['method_label'] = labels.get(r['method'], 'نامشخص')
        account = r['account'].name if r['account'] else '—'
        key = (r['method_label'], account)
        groups[key] = groups.get(key, Decimal('0')) + r['amount']
        if r['method'] == PaymentMethod.INSURANCE:
            insurance += r['amount']      # پول دریافتی نیست
        else:
            total += r['amount']

    return render(request, 'reception/cash_report.html', {
        'rows': rows,
        'groups': sorted(groups.items()),
        'total': total,
        'insurance': insurance,
        'from_jalali': to_persian_date_str(d_from),
        'to_jalali': to_persian_date_str(d_to),
    })