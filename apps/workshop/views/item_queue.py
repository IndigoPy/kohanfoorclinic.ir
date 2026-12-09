from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render

from apps.core.decorators import group_required
from apps.workshop.constants import ITEM_STAGE_STATUSES
from apps.workshop.selectors.actions import can_cancel_item, get_available_item_actions
from apps.workshop.selectors.items import get_stage_tabs, workshop_items_queryset


@login_required
@group_required('Workshop')
def workshop_item_queue(request):
    stage = request.GET.get('stage', 'queue')
    if stage not in ITEM_STAGE_STATUSES:
        stage = 'queue'

    search = request.GET.get('q', '').strip()
    priority = request.GET.get('priority', '').strip()
    send_to = request.GET.get('send_to', '').strip()
    overdue = request.GET.get('overdue') == '1'

    items = workshop_items_queryset(
        stage=stage, search=search, priority=priority,
        send_to=send_to, overdue=overdue,
    )
    page_obj = Paginator(items, 20).get_page(request.GET.get('page'))

    for item in page_obj:
        item.available_actions = get_available_item_actions(item)
        item.can_cancel = can_cancel_item(item)

    params = request.GET.copy()
    params.pop('page', None)

    return render(request, 'workshop/item_queue.html', {
        'items': page_obj,
        'stage': stage,
        'stage_tabs': get_stage_tabs(),
        'search': search,
        'selected_priority': priority,
        'selected_send_to': send_to,
        'overdue': overdue,
        'query_string': params.urlencode(),
    })