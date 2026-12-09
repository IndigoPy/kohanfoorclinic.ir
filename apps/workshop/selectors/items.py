from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.utils import timezone

from apps.reception.models import OrderItem
from apps.reception.utils import normalize_digits
from apps.workshop.constants import ITEM_STAGES, ITEM_STAGE_STATUSES

PRIORITY_RANK = Case(
    When(priority='urgent', then=Value(0)),
    When(priority='fast', then=Value(1)),
    default=Value(2),
    output_field=IntegerField(),
)


def _base():
    # اقلام پیش‌نویس (فاز اندازه‌گیری) هنوز به کارگاه نرسیده‌اند
    return OrderItem.objects.exclude(order__status='draft')


def get_stage_tabs():
    """تعداد اقلام هر مرحله با یک کوئری."""
    counts = _base().aggregate(**{
        f'c_{key}': Count('pk', filter=Q(status__in=statuses))
        for key, _label, _icon, statuses in ITEM_STAGES
    })
    return [
        {'key': key, 'label': label, 'icon': icon, 'count': counts[f'c_{key}']}
        for key, label, icon, _statuses in ITEM_STAGES
    ]


def workshop_items_queryset(*, stage, search='', priority='', send_to='', overdue=False):
    qs = (
        _base()
        .filter(status__in=ITEM_STAGE_STATUSES[stage])
        .select_related('order', 'order__patient', 'service', 'variant', 'cancelled_by')
        .prefetch_related('designs__design')
    )

    for term in normalize_digits(search).split():
        cond = (
            Q(order__patient__first_name__icontains=term) |
            Q(order__patient__last_name__icontains=term) |
            Q(order__patient__case_number__icontains=term) |
            Q(order__patient__phone__icontains=term) |
            Q(service__name__icontains=term) |
            Q(supplier_name__icontains=term)
        )
        if term.isdigit():
            cond |= Q(order_id=int(term))
        qs = qs.filter(cond)

    if priority in ('normal', 'fast', 'urgent'):
        qs = qs.filter(priority=priority)
    if send_to in ('workshop', 'manufacturer'):
        qs = qs.filter(send_to=send_to)
    if overdue:
        qs = qs.filter(expected_delivery_date__lt=timezone.localdate())

    return qs.annotate(priority_rank=PRIORITY_RANK).order_by(
        'priority_rank',
        F('expected_delivery_date').asc(nulls_last=True),
        'created_at',
        'id',
    )