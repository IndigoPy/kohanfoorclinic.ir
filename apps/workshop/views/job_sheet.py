from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from apps.core.decorators import group_required
from apps.reception.models import OrderItem
from apps.workshop.constants import RELEASED_ITEM_STATUSES
from apps.workshop.services.specs import get_spec_context


@login_required
@group_required('Workshop', 'Reception')
def item_job_sheet(request, item_id):
    item = get_object_or_404(
        OrderItem.objects.select_related(
            'order', 'order__patient', 'service', 'variant',
        ).prefetch_related(
            'designs__design', 'service__measurements', 'service__dynamic_fields',
        ),
        pk=item_id,
    )

    # برگه ساخت فقط برای اقلامی است که به کارگاه/تولیدکننده رسیده‌اند
    if item.status not in RELEASED_ITEM_STATUSES:
        raise Http404

    item.spec = get_spec_context(item)
    designs = list(item.designs.all())

    return render(request, 'workshop/job_sheet.html', {
        'item': item,
        'order': item.order,
        'patient': item.order.patient,
        'designs_both': [d for d in designs if not d.side],
        'designs_right': [d for d in designs if d.side == 'right'],
        'designs_left': [d for d in designs if d.side == 'left'],
        'printed_at': timezone.now(),
    })