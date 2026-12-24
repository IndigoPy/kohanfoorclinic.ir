# apps/workshop/selectors/orders.py

from django.db.models import Prefetch

from apps.reception.models import Order, OrderItem
from apps.workshop.constants import RELEASED_ITEM_STATUSES
from django.utils import timezone
from apps.workshop.constants import (
    ITEM_STATUS_AWAITING_SUPPLIER, ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    ITEM_STATUS_READY, RELEASED_ITEM_STATUSES, TERMINAL_ITEM_STATUSES,
)

ACTIVE_ITEM_STATUSES = RELEASED_ITEM_STATUSES - TERMINAL_ITEM_STATUSES

def workshop_orders_queryset():
    workshop_items = OrderItem.objects.filter(
        status__in=RELEASED_ITEM_STATUSES,
    ).select_related(
        'service', 'variant', 'specs_completed_by', 'delivered_by',
    ).prefetch_related(
        'designs__design', 'service__measurements', 'service__dynamic_fields',
        'materials__material',
    ).order_by('expected_delivery_date', 'created_at')

    return Order.objects.filter(
        items__status__in=RELEASED_ITEM_STATUSES,
    ).exclude(status='draft').select_related(
        'patient', 'examination', 'created_by', 'ready_by',
    ).prefetch_related(
        Prefetch('items', queryset=workshop_items, to_attr='workshop_items'),
        'scans__technician',
    ).distinct()
    
def apply_quick_filter(orders, quick):
    today = timezone.localdate()
    if quick == 'today':
        return orders.filter(items__expected_delivery_date=today,
                             items__status__in=ACTIVE_ITEM_STATUSES).distinct()
    if quick == 'overdue':
        return orders.filter(items__expected_delivery_date__lt=today,
                             items__status__in=ACTIVE_ITEM_STATUSES).distinct()
    if quick == 'awaiting_supplier':
        return orders.filter(items__status__in=[ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
                                                ITEM_STATUS_AWAITING_SUPPLIER]).distinct()
    if quick == 'ready':
        return orders.filter(items__status=ITEM_STATUS_READY).distinct()
    return orders