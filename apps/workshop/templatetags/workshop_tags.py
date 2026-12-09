from django import template
from django.utils.html import format_html

from apps.reception.models import Order, OrderItem
from apps.workshop.constants import ITEM_STATUS_UI, ORDER_STATUS_UI

register = template.Library()

_ITEM_LABELS = dict(OrderItem.ITEM_STATUS_CHOICES)
_ORDER_LABELS = dict(Order.STATUS_CHOICES)
_DEFAULT_UI = ("secondary", "fas fa-info-circle")


def _badge(status, labels, ui, size):
    if not status:
        return ''
    tone, icon = ui.get(status, _DEFAULT_UI)
    css = f'ws-badge ws-badge-{tone}'
    if size == 'sm':
        css += ' ws-badge-sm'
    return format_html(
        '<span class="{}"><i class="{}"></i> {}</span>',
        css, icon, labels.get(status, status),
    )


@register.filter
def item_status_badge(status, size=''):
    """{{ item.status|item_status_badge }} یا {{ item.status|item_status_badge:"sm" }}"""
    return _badge(status, _ITEM_LABELS, ITEM_STATUS_UI, size)


@register.filter
def order_status_badge(status, size=''):
    return _badge(status, _ORDER_LABELS, ORDER_STATUS_UI, size)