from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.reception.utils import normalize_digits

from .models import (Material, OrderItemMaterial, PurchaseReceipt, ServiceMaterialUsage,
                     StockMovement)

TRUE = (True, 'true', 'True', 'on', '1', 1)
Q2, Q4 = Decimal('0.01'), Decimal('0.0001')
FEET_PER_ITEM = Decimal('2')          # هر قلم = یک جفت


class InsufficientStockError(ValueError):
    pass


def D(v, default=None):
    try:
        return Decimal(normalize_digits(v).replace('٫', '.').replace(',', '').strip())
    except (InvalidOperation, AttributeError):
        return default


@transaction.atomic
def post_movement(*, material, movement_type, quantity, unit_cost=None, user=None,
                  occurred_at=None, **extra):
    """تنها راه تغییر موجودی. quantity با علامت. میانگین موزون متحرک."""
    qty = Decimal(quantity)
    if qty == 0:
        raise ValueError('مقدار نمی‌تواند صفر باشد.')
    m = Material.objects.select_for_update().get(pk=material.pk)
    on_hand = m.quantity_on_hand

    if qty > 0:
        cost = (Decimal(unit_cost) if unit_cost is not None else m.avg_cost).quantize(Q4)
        base = max(on_hand, Decimal('0'))
        if base + qty > 0:
            m.avg_cost = ((base * m.avg_cost + qty * cost) / (base + qty)).quantize(Q4)
        if movement_type in (StockMovement.PURCHASE, StockMovement.OPENING):
            m.last_cost = cost
    else:
        cost = m.avg_cost
        if on_hand + qty < 0 and not getattr(settings, 'INVENTORY_ALLOW_NEGATIVE', True):
            raise InsufficientStockError(
                f'موجودی «{m.name}» کافی نیست (موجود: {on_hand:f} {m.unit}، نیاز: {-qty:f}).')

    m.quantity_on_hand = on_hand + qty
    m.save(update_fields=['quantity_on_hand', 'avg_cost', 'last_cost', 'updated_at'])
    return StockMovement.objects.create(
        material=m, movement_type=movement_type, quantity=qty, unit_cost=cost,
        total_cost=(qty * cost).quantize(Q2), balance_after=m.quantity_on_hand,
        occurred_at=occurred_at or timezone.now(),
        created_by=user if getattr(user, 'is_authenticated', False) else None, **extra)


@transaction.atomic
def post_receipt(receipt, user=None):
    """خرید را در انبار ثبت می‌کند (فقط خطوطی که هنوز ثبت نشده‌اند)، با تبدیل واحد خرید به مصرف."""
    when = timezone.make_aware(datetime.combine(receipt.date.togregorian(), time(12, 0)))
    lines = receipt.lines.select_for_update().filter(movement__isnull=True).select_related('material')
    for line in lines:
        m = line.material
        factor = m.conversion_factor if m.purchase_unit else Decimal('1')
        line.factor_used = factor
        line.movement = post_movement(
            material=m, movement_type=StockMovement.PURCHASE,
            quantity=line.quantity * factor, unit_cost=line.unit_price / factor,
            user=user, occurred_at=when, supplier=receipt.supplier,
            document_no=receipt.invoice_no,
            note=f'خرید #{receipt.pk}: {line.quantity:f} {m.buy_unit_label}')
        line.save(update_fields=['movement', 'factor_used'])
    if not receipt.is_posted:
        PurchaseReceipt.objects.filter(pk=receipt.pk).update(is_posted=True)


@transaction.atomic
def adjust_to_count(material, counted, user=None, unit_cost=None, note=''):
    """شمارش فیزیکی → اختلاف را حرکت ثبت می‌کند. اولین بار «موجودی اول دوره» است."""
    m = Material.objects.select_for_update().get(pk=material.pk)
    diff = Decimal(counted) - m.quantity_on_hand
    if diff == 0:
        return None
    mtype = StockMovement.ADJUSTMENT if m.movements.exists() else StockMovement.OPENING
    return post_movement(material=m, movement_type=mtype, quantity=diff,
                         unit_cost=unit_cost if diff > 0 else None, user=user,
                         note=note or 'اصلاح بر اساس شمارش')


# ───────────── دستور ساخت و مصرف قلم ─────────────

def _area_for_item(rule, item):
    """مصرف تخمینی برای هر پا بر اساس طول پا؛ None اگر اندازه یا ردیف جدول نباشد."""
    m = item.measurements or {}
    if m.get('different_sizes'):
        lens = [D((m.get(side) or {}).get('foot_length')) for side in ('right', 'left')]
        lens = [x for x in lens if x]
    else:
        v = D(m.get('foot_length'))
        lens = [v] if v else []
    if not lens and item.foot_length:
        lens = [Decimal(item.foot_length)]
    if not lens:
        return None

    total = Decimal('0')
    for length in lens:
        row = rule.size_rules.filter(foot_length_min__lte=length, foot_length_max__gte=length).first()
        if row is None:
            return None
        total += row.quantity_per_foot
    return total / Decimal(len(lens))


def estimate_item_usage(item):
    """→ {Material: مقدار تخمینی کل قلم}"""
    dyn = item.dynamic_fields or {}
    designs = list(item.designs.all())
    out = defaultdict(Decimal)

    rules = (ServiceMaterialUsage.objects.filter(service=item.service)
             .select_related('option__field', 'design', 'material'))
    for r in rules:
        mult = Decimal('1')
        if r.option_id:
            f = r.option.field
            raw = dyn.get(f.name)
            if f.field_type == 'checkbox':
                hit = raw in TRUE and r.option.option == 'true'
            else:
                hit = raw not in (None, '') and str(raw).strip() == r.option.option.strip()
            if not hit:
                continue
            if r.multiply_by_coefficient:
                mult = D(dyn.get(f'{f.name}__coef'), Decimal('1')) or Decimal('1')
        elif r.design_id:
            rows = [d for d in designs if d.design_id == r.design_id]
            if not rows:
                continue
            mult = sum((d.coefficient if r.multiply_by_coefficient else Decimal('1') for d in rows),
                       Decimal('0'))

        if r.scale_by_size:
            per_foot = _area_for_item(r, item)
            if per_foot is None:
                continue                       # هنوز اندازه ثبت نشده
            amount = per_foot * FEET_PER_ITEM * mult
        else:
            amount = (r.quantity or Decimal('0')) * mult
        out[r.material] += amount * r.factor * item.quantity
    return out


def ensure_plan(item, force=False):
    """مصرف تخمینی را (یک بار) می‌سازد. force=True فقط خطوط BOM ثبت‌نشده را از نو می‌سازد."""
    qs = item.materials.filter(source='bom')
    if qs.exists() and not force:
        return 0
    qs.filter(movement__isnull=True).delete()
    n = 0
    for material, qty in estimate_item_usage(item).items():
        if qty > 0:
            OrderItemMaterial.objects.create(order_item=item, material=material,
                                             planned_qty=qty, source='bom')
            n += 1
    return n


@transaction.atomic
def post_item_consumption(item, user=None):
    """مصرف ثبت‌نشده‌ی قلم را از انبار کم می‌کند. ایدمپوتنت."""
    pending = (item.materials.select_for_update().filter(movement__isnull=True)
               .select_related('material'))
    for line in pending:
        qty = line.final_qty
        if not qty or qty <= 0:
            line.delete()
            continue
        mv = post_movement(
            material=line.material, movement_type=StockMovement.CONSUMPTION, quantity=-qty,
            user=user, order_item=item,
            note=f'سفارش #{item.order_id} / قلم #{item.pk} — {item.service.name}')
        line.movement, line.unit_cost, line.total_cost = mv, mv.unit_cost, -mv.total_cost
        line.save(update_fields=['movement', 'unit_cost', 'total_cost'])


def discard_unposted(item):
    item.materials.filter(movement__isnull=True).delete()