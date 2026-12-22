from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.inventory import services as inv
from apps.inventory.models import Material, OrderItemMaterial
from apps.reception.models import OrderItem
from apps.workshop.constants import RELEASED_ITEM_STATUSES, TERMINAL_ITEM_STATUSES
from apps.workshop.views.actions import _get_next_url

ACTIVE = RELEASED_ITEM_STATUSES - TERMINAL_ITEM_STATUSES


@login_required
@group_required('Workshop')
@require_POST
@transaction.atomic
def update_item_materials(request, item_id):
    item = get_object_or_404(
        OrderItem.objects.select_for_update(of=('self',)).select_related('order'), pk=item_id)
    back = redirect(_get_next_url(request, item))
    if item.status not in ACTIVE:
        messages.error(request, 'در وضعیت فعلی امکان ویرایش مصرف مواد وجود ندارد.')
        return back

    if request.POST.get('action') == 'reset':
        n = inv.ensure_plan(item, force=True)
        messages.success(request, f'مصرف تخمینی از دستور ساخت بازسازی شد ({n} ردیف).')
        return back

    for line in item.materials.filter(movement__isnull=True):
        if request.POST.get(f'del_{line.id}'):
            line.delete()
            continue
        raw = request.POST.get(f'qty_{line.id}')
        if raw is not None and raw.strip() != '':
            qty = inv.D(raw)
            if qty is None or qty < 0:
                messages.error(request, f'مقدار «{line.material.name}» معتبر نیست.')
                transaction.set_rollback(True)
                return back
            line.actual_qty = qty
            line.save(update_fields=['actual_qty'])

    mid, qty = request.POST.get('new_material'), inv.D(request.POST.get('new_qty', ''))
    if mid and qty and qty > 0:
        material = Material.objects.filter(pk=mid, is_active=True).first()
        if material:
            OrderItemMaterial.objects.create(
                order_item=item, material=material, actual_qty=qty, planned_qty=0, source='manual')
    messages.success(request, 'مصرف مواد ذخیره شد.')
    return back