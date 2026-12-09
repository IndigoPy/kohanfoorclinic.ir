from collections import Counter, defaultdict

from django.utils import timezone

from apps.reception.models import OrderItem


def build_report(date_from, date_to):
    """گزارش بازه [date_from, date_to] (هر دو date میلادی، شامل ابتدا و انتها)."""

    # ── تحویل‌شده‌ها و زمان چرخه (از ثبت قلم تا تحویل) ──
    delivered = list(
        OrderItem.objects
        .filter(status='delivered', delivered_at__range=(date_from, date_to))
        .values('created_at', 'delivered_at', 'service__name', 'send_to')
    )
    lead_days = [
        max(0, (r['delivered_at'] - timezone.localtime(r['created_at']).date()).days)
        for r in delivered
    ]
    by_service = Counter(r['service__name'] for r in delivered).most_common(10)
    by_route = Counter(r['send_to'] for r in delivered)

    # ── لغوشده‌ها ──
    cancelled_qs = OrderItem.objects.filter(
        status='cancelled', cancelled_at__date__range=(date_from, date_to))
    cancelled = list(
        cancelled_qs
        .select_related('order__patient', 'service', 'cancelled_by')
        .order_by('-cancelled_at')[:30]
    )

    # ── عملکرد تولیدکنندگان ──
    suppliers = defaultdict(lambda: {'count': 0, 'late': 0, 'late_days': 0})
    received = OrderItem.objects.filter(
        supplier_received_at__range=(date_from, date_to)
    ).values('supplier_name', 'supplier_received_at', 'supplier_expected_date')
    for r in received:
        row = suppliers[r['supplier_name'] or 'نامشخص']
        row['count'] += 1
        if r['supplier_expected_date'] and r['supplier_received_at'] > r['supplier_expected_date']:
            row['late'] += 1
            row['late_days'] += (r['supplier_received_at'] - r['supplier_expected_date']).days
    supplier_rows = sorted(
        ({'name': k, **v, 'avg_late': round(v['late_days'] / v['late'], 1) if v['late'] else 0}
         for k, v in suppliers.items()),
        key=lambda x: -x['count'],
    )

    return {
        'delivered_count': len(delivered),
        'avg_lead_days': round(sum(lead_days) / len(lead_days), 1) if lead_days else None,
        'max_lead_days': max(lead_days) if lead_days else None,
        'by_service': by_service,
        'workshop_count': by_route.get('workshop', 0),
        'manufacturer_count': by_route.get('manufacturer', 0),
        'cancelled_count': cancelled_qs.count(),
        'cancelled': cancelled,
        'suppliers': supplier_rows,
    }