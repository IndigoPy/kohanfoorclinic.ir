from decimal import Decimal

from django.db.models import Count, F, Sum

from apps.reception.models import OrderItem

from .models import Material, OrderItemMaterial
from .models import StockMovement as SM


def stock_valuation():
    return sum((m.stock_value for m in Material.objects.filter(is_active=True)), Decimal('0'))


def cogs(date_from, date_to):
    """بهای مصرف مواد در بازه (تاریخ میلادی). برای سود و زیان."""
    qs = SM.objects.filter(occurred_at__date__range=(date_from, date_to))

    def total(types):
        return -(qs.filter(movement_type__in=types).aggregate(s=Sum('total_cost'))['s'] or Decimal('0'))

    consumption = total([SM.CONSUMPTION])
    waste = total([SM.WASTE])
    adjustment = total([SM.ADJUSTMENT])          # مثبت = زیان کسری شمارش
    return {'consumption': consumption, 'waste': waste, 'adjustment_loss': adjustment,
            'total': consumption + waste + adjustment}


def item_material_cost(item):
    """بهای واقعی مواد یک قلم (برای سودآوری هر سفارش)."""
    return item.materials.filter(movement__isnull=False).aggregate(
        s=Sum('total_cost'))['s'] or Decimal('0')


def estimate_accuracy(date_from, date_to):
    """مصرف واقعی در برابر تخمینی (فقط ردیف‌هایی که کارگاه مقدار واقعی وارد کرده)."""
    rows = (OrderItemMaterial.objects
            .filter(movement__isnull=False, source='bom', planned_qty__gt=0,
                    actual_qty__isnull=False,
                    movement__occurred_at__date__range=(date_from, date_to))
            .values('material__name')
            .annotate(planned=Sum('planned_qty'), actual=Sum('actual_qty'), n=Count('id')))
    out = []
    for r in rows:
        ratio = (r['actual'] / r['planned']) if r['planned'] else None
        out.append({'name': r['material__name'], 'n': r['n'], 'planned': r['planned'],
                    'actual': r['actual'], 'ratio': ratio})
    return out


def build_report(date_from, date_to):
    mv = SM.objects.filter(occurred_at__date__range=(date_from, date_to))

    consumption = [
        {'name': r['material__name'], 'unit': r['material__unit'], 'qty': -r['qty'], 'cost': -r['cost']}
        for r in mv.filter(movement_type=SM.CONSUMPTION)
        .values('material__name', 'material__unit').annotate(qty=Sum('quantity'), cost=Sum('total_cost'))
        .order_by('cost')
    ]
    purchases = list(
        mv.filter(movement_type=SM.PURCHASE).values('supplier__name')
        .annotate(total=Sum('total_cost'), n=Count('id')).order_by('-total'))
    losses = list(
        mv.filter(movement_type__in=[SM.WASTE, SM.ADJUSTMENT], quantity__lt=0)
        .select_related('material', 'created_by').order_by('-occurred_at')[:50])

    items = (OrderItem.objects
             .filter(status='delivered', delivered_at__range=(date_from, date_to))
             .select_related('order__patient', 'service')
             .prefetch_related('designs', 'materials'))
    rows, by_service = [], {}
    rev_total = cost_total = Decimal('0')
    for it in items:
        revenue = it.item_total
        cost = sum((l.total_cost for l in it.materials.all() if l.movement_id), Decimal('0'))
        rows.append({'item': it, 'revenue': revenue, 'cost': cost, 'profit': revenue - cost})
        rev_total += revenue
        cost_total += cost
        s = by_service.setdefault(it.service.name, {'name': it.service.name, 'n': 0,
                                                    'revenue': Decimal('0'), 'cost': Decimal('0')})
        s['n'] += it.quantity
        s['revenue'] += revenue
        s['cost'] += cost
    services_rows = sorted(by_service.values(), key=lambda x: -(x['revenue'] - x['cost']))
    for s in services_rows:
        s['profit'] = s['revenue'] - s['cost']

    return {
        'valuation': stock_valuation(),
        'low_stock': Material.objects.filter(is_active=True, min_stock__gt=0,
                                             quantity_on_hand__lte=F('min_stock')),
        'consumption': consumption,
        'purchases': purchases,
        'purchases_total': sum((p['total'] for p in purchases), Decimal('0')),
        'losses': losses,
        'cogs': cogs(date_from, date_to),
        'accuracy': estimate_accuracy(date_from, date_to),
        'profit_rows': sorted(rows, key=lambda r: r['profit'])[:40],
        'profit_services': services_rows,
        'revenue_total': rev_total, 'material_cost_total': cost_total,
        'profit_total': rev_total - cost_total,
    }