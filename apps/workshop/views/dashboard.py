# apps/workshop/views/dashboard.py

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import render
from apps.workshop.selectors.items import get_stage_tabs
from apps.core.decorators import group_required
from apps.reception.models import Order
from apps.workshop.selectors.orders import (
    apply_quick_filter,
    workshop_orders_queryset,
)


@login_required
@group_required('workshop')
def workshop_dashboard(request):
    active_orders = workshop_orders_queryset().exclude(
        status__in=['delivered', 'cancelled']
    )

    stats = active_orders.aggregate(
        confirmed=Count('pk', filter=Q(status='confirmed'), distinct=True),
        manufacturing=Count('pk', filter=Q(status='manufacturing'), distinct=True),
        ready=Count('pk', filter=Q(status='ready'), distinct=True),
        urgent=Count('pk', filter=Q(priority='urgent'), distinct=True),
    )
    stats['overdue'] = apply_quick_filter(active_orders, 'overdue').count()
    stats['awaiting_supplier'] = apply_quick_filter(
        active_orders, 'awaiting_supplier'
    ).count()
    stats['measurement'] = Order.objects.filter(
        status='draft', measurement_status='requested'
    ).count()

    latest_orders = active_orders.order_by('-created_at', '-id')[:12]
    return render(request, 'workshop/dashboard.html', {
        'stats': stats,
        'latest_orders': latest_orders,
        'stage_tabs': get_stage_tabs(),
    })