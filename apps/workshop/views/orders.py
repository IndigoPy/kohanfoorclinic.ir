# apps/workshop/views/orders.py

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.decorators import group_required
from apps.reception.models import Order, OrderItem
from apps.workshop.selectors.orders import workshop_orders_queryset
from apps.workshop.selectors.actions import can_cancel_item, get_available_item_actions
from django.utils import timezone
from apps.workshop.constants import (
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    ITEM_STATUS_AWAITING_SUPPLIER,
    ITEM_STATUS_READY,
    RELEASED_ITEM_STATUSES,
    TERMINAL_ITEM_STATUSES,
    SEND_TO_MANUFACTURER,
    SUPPLIER_INFO_EDITABLE_STATUSES,
)
from apps.workshop.services.specs import get_spec_context
from apps.reception.utils import normalize_digits, to_persian_date_str
from apps.workshop.selectors.orders import workshop_orders_queryset, apply_quick_filter
from apps.inventory.models import Material

ACTIVE_ITEM_STATUSES = RELEASED_ITEM_STATUSES - TERMINAL_ITEM_STATUSES

@login_required
@group_required('workshop')
def workshop_order_list(request):
    orders = workshop_orders_queryset()

    search = normalize_digits(request.GET.get('q', '')).strip()
    status = request.GET.get('status', '').strip()
    priority = request.GET.get('priority', '').strip()
    quick = request.GET.get('quick', '').strip()

    for term in search.split():
        cond = (Q(patient__first_name__icontains=term) |
                Q(patient__last_name__icontains=term) |
                Q(patient__case_number__icontains=term) |
                Q(patient__phone__icontains=term) |
                Q(items__service__name__icontains=term))
        if term.isdigit():
            cond |= Q(id=int(term))
        orders = orders.filter(cond)

    if status:
        orders = orders.filter(status=status)
    if priority:
        orders = orders.filter(priority=priority)

    orders = apply_quick_filter(orders, quick).order_by('-created_at', '-id')
    page_obj = Paginator(orders, 20).get_page(request.GET.get('page'))

    params = request.GET.copy()
    params.pop('page', None)
    query_string = params.urlencode()
    params.pop('quick', None)
    base_query = params.urlencode()

    return render(request, 'workshop/order_list.html', {
        'orders': page_obj,
        'search_query': search,
        'selected_status': status,
        'selected_priority': priority,
        'quick_filter': quick,
        'status_choices': [(v, l) for v, l in Order.STATUS_CHOICES
                           if v not in ('draft', 'cancelled')],
        'priority_choices': Order.PRIORITY_CHOICES,
        'query_string': query_string,
        'base_query': base_query,
    })


@login_required
@group_required('workshop')
def workshop_order_detail(request, order_id):
    order = get_object_or_404(
        workshop_orders_queryset(),
        id=order_id,
    )

    if order.status == 'draft':
        messages.error(
            request,
            'سفارش پیش‌نویس هنوز به کارگاه ارسال نشده است.'
        )
        return redirect('workshop:order-list')

    logs = order.workshop_logs.select_related(
        'created_by',
        'item',
        'item__service',
    ).order_by('-created_at')[:50]

    for item in order.workshop_items:
        item.available_actions = get_available_item_actions(item)
        item.spec = get_spec_context(item)
        item.materials_editable = item.status in ACTIVE_ITEM_STATUSES
        item.can_cancel = can_cancel_item(item)
        item.supplier_editable = (
            item.send_to == SEND_TO_MANUFACTURER
            and item.status in SUPPLIER_INFO_EDITABLE_STATUSES
        )
        item.supplier_expected_jalali = to_persian_date_str(item.supplier_expected_date)
            
    patient_orders_count = Order.objects.filter(
        patient=order.patient
    ).exclude(status='draft').count()
        
    context = {
        'order': order,
        'patient': order.patient,
        'patient_orders_count': patient_orders_count,
        'workshop_items': order.workshop_items,
        'item_status_choices': OrderItem.ITEM_STATUS_CHOICES,
        'workshop_logs': logs,
        'inventory_materials': Material.objects.filter(is_active=True).order_by('kind', 'name'),
    }

    return render(request, 'workshop/order_detail.html', context)
