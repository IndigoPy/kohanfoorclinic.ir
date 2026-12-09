from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models import OrderItem
from apps.workshop.services.measurement import sync_measurement_status
from apps.workshop.services.specs import save_item_specs, specs_edit_block_reason
from apps.workshop.views.actions import _get_next_url


@login_required
@group_required('Workshop')
@require_POST
@transaction.atomic
def update_item_specs(request, item_id):
    item = get_object_or_404(
        OrderItem.objects.select_for_update(of=('self',)).select_related(
            'order', 'order__patient', 'service'),
        pk=item_id,
    )

    reason = specs_edit_block_reason(item)
    if reason:
        messages.error(request, reason)
        return redirect(_get_next_url(request, item))

    complete = request.POST.get('action') == 'complete'
    try:
        changed = save_item_specs(item=item, post=request.POST, user=request.user, complete=complete)
        if complete and sync_measurement_status(item.order, user=request.user):
            messages.success(request, 'همهٔ مشخصات تکمیل شد؛ پرونده به پذیرش بازگشت.')
        elif complete:
            messages.success(request, 'مشخصات محصول تکمیل و تایید شد.')
        elif changed:
            messages.success(request, 'پیش‌نویس مشخصات ذخیره شد.')
        else:
            messages.info(request, 'تغییری در مشخصات ایجاد نشده است.')

    except ValueError as exc:
        messages.error(request, str(exc))

    return redirect(_get_next_url(request, item))