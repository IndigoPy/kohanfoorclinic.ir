from datetime import timedelta

from django.core.management.base import BaseCommand
from django.urls import reverse
from django.utils import timezone

from apps.core.notifications import notify_groups
from apps.reception.models import OrderItem
from apps.workshop.constants import (
    ITEM_STATUS_AWAITING_SUPPLIER,
    LOCKED_ORDER_STATUSES,
    RELEASED_ITEM_STATUSES,
    TERMINAL_ITEM_STATUSES,
)

ACTIVE_STATUSES = RELEASED_ITEM_STATUSES - TERMINAL_ITEM_STATUSES


class Command(BaseCommand):
    help = 'اعلان تاخیر تولیدکننده و تاخیر تحویل به بیمار (روزی یک بار با cron اجرا شود).'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='فقط شمارش کن و اعلانی نساز.')

    def handle(self, *args, **options):
        dry = options['dry_run']
        today = timezone.localdate()
        tomorrow = today + timedelta(days=1)
        sent = 0

        # ۱) تولیدکننده: موعد گذشته، یا موعد فردا
        supplier_items = (
            OrderItem.objects
            .filter(status=ITEM_STATUS_AWAITING_SUPPLIER,
                    supplier_expected_date__isnull=False,
                    supplier_expected_date__lte=tomorrow)
            .exclude(order__status__in=LOCKED_ORDER_STATUSES)
            .select_related('order__patient', 'service')
        )
        for item in supplier_items:
            delay = (today - item.supplier_expected_date).days
            who = f'«{item.service.name}» — {item.order.patient.full_name}'
            supplier = item.supplier_name or 'تولیدکننده'
            if delay > 0:
                title = 'تاخیر تولیدکننده'
                message = f'{who}: {delay} روز از موعد دریافت از «{supplier}» گذشته است.'
            else:
                title = 'موعد دریافت از تولیدکننده'
                message = f'{who}: موعد دریافت از «{supplier}» فرا رسیده است.' \
                    if delay == 0 else \
                    f'{who}: موعد دریافت از «{supplier}» فردا است.'
            sent += 1
            if not dry:
                notify_groups(
                    ('Workshop',), title=title, message=message,
                    url=reverse('workshop:order-detail', args=[item.order_id]),
                    dedupe_today=True,
                )

        # ۲) تاخیر تحویل به بیمار
        late_items = (
            OrderItem.objects
            .filter(status__in=ACTIVE_STATUSES,
                    expected_delivery_date__lt=today)
            .exclude(order__status__in=LOCKED_ORDER_STATUSES)
            .select_related('order__patient', 'service')
        )
        
        for item in late_items:
            delay = (today - item.expected_delivery_date).days
            message = (f'«{item.service.name}» — {item.order.patient.full_name}: '
                       f'{delay} روز از موعد تحویل به بیمار گذشته است.')
            sent += 1
            if not dry:
                notify_groups(
                    ('Workshop',), title='تاخیر در تحویل', message=message,
                    url=reverse('workshop:order-detail', args=[item.order_id]),
                    dedupe_today=True,
                )
                notify_groups(
                    ('Reception',), title='تاخیر در تحویل', message=message,
                    url=reverse('reception:patient-detail', args=[item.order.patient_id]),
                    dedupe_today=True,
                )

        label = 'مورد شناسایی شد (اعلانی ساخته نشد)' if dry else 'مورد پردازش شد'
        self.stdout.write(self.style.SUCCESS(f'{sent} {label}.'))