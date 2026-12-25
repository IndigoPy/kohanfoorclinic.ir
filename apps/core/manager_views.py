from decimal import Decimal

import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import DecimalField, F, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import render
from django.utils import timezone

from apps.core.decorators import group_required
from apps.reception.models import Order, OrderItem, Payment, VisitFee
from apps.reception.utils import parse_jalali_date, to_persian_date_str

ZERO = Decimal('0')
EXCLUDED = ('draft', 'cancelled')


def _total(qs, field):
    return qs.aggregate(s=Sum(field))['s'] or ZERO


def _range(request):
    today = timezone.localdate()
    first = jdatetime.date.fromgregorian(date=today).replace(day=1).togregorian()
    raw_from = request.GET.get('from', '').strip()
    raw_to = request.GET.get('to', '').strip()
    d_from = parse_jalali_date(raw_from) if raw_from else first
    d_to = parse_jalali_date(raw_to) if raw_to else today
    if not d_from or not d_to or d_from > d_to:
        messages.error(request, 'بازه‌ی تاریخ معتبر نیست (مثال: 1405/04/30).')
        return first, today
    return d_from, d_to


@login_required
@group_required('Manager')
def manager_dashboard(request):
    today = timezone.localdate()
    d_from, d_to = _range(request)

    # ── فروش و دریافتی ──
    orders = (Order.objects.exclude(status__in=EXCLUDED)
              .filter(order_date__date__range=(d_from, d_to)))
    sales = _total(orders, 'total_price')
    payments = (Payment.objects.filter(paid_at__date__range=(d_from, d_to))
                .exclude(method='insurance'))
    fees = VisitFee.objects.filter(
        status='paid', paid_at__date__range=(d_from, d_to))
    visit_total = _total(fees.exclude(method='insurance'), 'amount')
    received = _total(payments, 'amount') + visit_total

    # ── سود مواد و زمان تحویل (اقلام تحویل‌شده در بازه) ──
    items = (OrderItem.objects
             .filter(status='delivered', delivered_at__range=(d_from, d_to))
             .select_related('order', 'service')
             .prefetch_related('designs', 'materials'))
    revenue = cost = ZERO
    no_cost = on_time = with_due = 0
    services, all_days = {}, []
    for it in items:
        used = [m for m in it.materials.all() if m.movement_id]
        item_cost = sum((m.total_cost for m in used), ZERO)
        item_revenue = it.item_total
        days = max(0, (it.delivered_at
                       - timezone.localtime(it.order.order_date).date()).days)
        revenue += item_revenue
        cost += item_cost
        all_days.append(days)
        no_cost += not used
        if it.expected_delivery_date:
            with_due += 1
            on_time += it.delivered_at <= it.expected_delivery_date

        row = services.setdefault(it.service_id, {
            'name': it.service.name, 'count': 0, 'days': 0, 'items': 0,
            'revenue': ZERO, 'cost': ZERO})
        row['count'] += it.quantity
        row['items'] += 1
        row['days'] += days
        row['revenue'] += item_revenue
        row['cost'] += item_cost

    for row in services.values():
        row['profit'] = row['revenue'] - row['cost']
        row['avg_days'] = round(row['days'] / row['items'], 1)

    # ── بدهی فعلی (مستقل از بازه) ──
    debt_orders = (Order.objects.exclude(status__in=EXCLUDED)
                   .annotate(paid=Coalesce(
                       Sum('payments__amount'), Value(ZERO),
                       output_field=DecimalField(max_digits=14, decimal_places=2)))
                   .filter(total_price__gt=F('paid'))
                   .select_related('patient'))
    debtors = {}
    debt_total = debt_delivered = ZERO
    for o in debt_orders:
        remaining = o.total_price - o.paid
        debt_total += remaining
        if o.status == 'delivered':
            debt_delivered += remaining
        row = debtors.setdefault(o.patient_id, {'patient': o.patient, 'amount': ZERO})
        row['amount'] += remaining

    # ── دیرکرد فعلی ──
    late = list(OrderItem.objects
                .filter(expected_delivery_date__lt=today)
                .exclude(status__in=('draft', 'delivered', 'cancelled'))
                .exclude(order__status__in=EXCLUDED)
                .select_related('order__patient', 'service')
                .order_by('expected_delivery_date'))
    for it in late:
        it.late_days = (today - it.expected_delivery_date).days

    return render(request, 'core/manager_dashboard.html', {
        'from_jalali': to_persian_date_str(d_from),
        'to_jalali': to_persian_date_str(d_to),
        'sales': sales, 'orders_count': orders.count(),
        'received': received, 'visit_total': visit_total,
        'revenue': revenue, 'cost': cost, 'profit': revenue - cost,
        'no_cost': no_cost, 'items_count': len(all_days),
        'avg_days': round(sum(all_days) / len(all_days), 1) if all_days else None,
        'on_time_pct': round(on_time * 100 / with_due) if with_due else None,
        'services': sorted(services.values(), key=lambda r: -r['profit']),
        'debt_total': debt_total, 'debt_delivered': debt_delivered,
        'debtors': sorted(debtors.values(), key=lambda r: -r['amount'])[:20],
        'late': late[:30], 'late_count': len(late),
    })