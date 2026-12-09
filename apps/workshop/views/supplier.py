from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models import OrderItem
from apps.workshop.constants import RELEASED_ITEM_STATUSES
from apps.workshop.services.supplier import save_supplier_info
from apps.workshop.views.actions import _get_next_url


@login_required
@group_required('Workshop')
@require_POST
@transaction.atomic
def update_item_supplier(request, item_id):
    item = get_object_or_404(
        OrderItem.objects.select_for_update(of=('self',)).select_related('order'),
        pk=item_id,
    )

    if item.status not in RELEASED_ITEM_STATUSES:
        messages.error(request, 'این قلم هنوز به کارگاه ارسال نشده است.')
        return redirect(_get_next_url(request, item))

    try:
        changed = save_supplier_info(item=item, data=request.POST, user=request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        if changed:
            messages.success(request, 'اطلاعات تولیدکننده ذخیره شد.')
        else:
            messages.info(request, 'تغییری در اطلاعات تولیدکننده ایجاد نشده است.')

    return redirect(_get_next_url(request, item))