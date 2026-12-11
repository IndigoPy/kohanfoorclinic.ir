# apps/workshop/services/workflow.py

from django.db import transaction
from django.utils import timezone

from apps.reception.models import OrderInvoice, OrderItem
from apps.workshop.constants import (
    ITEM_STATUS_AWAITING_SUPPLIER,
    ITEM_STATUS_CANCELLED,
    ITEM_STATUS_DELIVERED,
    ITEM_STATUS_MANUFACTURING,
    ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
    ITEM_STATUS_QC_APPROVED,
    ITEM_STATUS_QC_PENDING,
    ITEM_STATUS_READY,
    ITEM_STATUS_READY_FOR_FITTING,
    ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
    ITEM_STATUS_TRANSITIONS,
    ITEM_STATUS_WORKSHOP_QUEUE,
    LOCKED_ORDER_STATUSES,
    PRE_RELEASE_ITEM_STATUSES,
    REASON_REQUIRED_STATUSES,
    SEND_TO_MANUFACTURER,
    SEND_TO_WORKSHOP,
    ITEM_STATUS_FITTING_COMPLETED,
    ITEM_STATUS_NEEDS_REVISION
)
from apps.workshop.exceptions import (
    InvalidItemTransitionError,
    InvalidWorkshopActionError,
    LockedOrderError,
    PaymentRequiredError,
    WorkshopWorkflowError,
)
from apps.workshop.services.order_sync import sync_order_status
from django.urls import reverse

from apps.core.notifications import notify_groups

SPECS_REQUIRED_STATUSES = {
    ITEM_STATUS_MANUFACTURING, ITEM_STATUS_AWAITING_SUPPLIER}


class WorkshopWorkflowService:
    """
    Central service for changing OrderItem production status.

    Views should not change item.status directly. All workflow changes should
    pass through this service to keep validation, logging, and order sync
    consistent.
    """

    def __init__(self, user):
        self.user = user

    @transaction.atomic
    def transition_item(self, item, new_status, description="", force=False, delivered_at=None):
        item = self._lock_item(item)
        self._validate_parent_order(item)

        old_status = item.status

        if old_status == new_status:
            return item

        if not force:
            self._validate_transition(
                old_status=old_status,
                new_status=new_status,
            )

        self._validate_status_matches_route(
            item=item,
            new_status=new_status,
        )

        if (not force and new_status in SPECS_REQUIRED_STATUSES
                and item.specs_status != 'completed'):
            raise InvalidWorkshopActionError(
                'ابتدا مشخصات و اندازه‌گیری این محصول باید تکمیل و تایید شود.'
            )

        description = (description or "").strip()

        if new_status in REASON_REQUIRED_STATUSES and not description:
            raise InvalidWorkshopActionError(
                'برای این تغییر وضعیت نوشتن دلیل الزامی است.'
            )

        if new_status == ITEM_STATUS_CANCELLED:
            self._validate_cancellation(item)

        elif not force and old_status in PRE_RELEASE_ITEM_STATUSES:
            # خروج از «در انتظار» یعنی ارسال به کارگاه/تولیدکننده
            self._validate_payment(item.order)

        if (not force and new_status == ITEM_STATUS_AWAITING_SUPPLIER
                and not item.supplier_name):
            raise InvalidWorkshopActionError(
                'ابتدا نام تولیدکننده را در بخش «اطلاعات تولیدکننده» ثبت کنید.'
            )

        if new_status == ITEM_STATUS_DELIVERED and delivered_at:
            if delivered_at > timezone.localdate():
                raise InvalidWorkshopActionError(
                    'تاریخ تحویل نمی‌تواند در آینده باشد.'
                )

        update_fields = ["status", "updated_at"]

        item.status = new_status

        if new_status == ITEM_STATUS_DELIVERED:
            item.delivered_at = delivered_at or timezone.localdate()
            item.delivered_by = self.user
            update_fields.extend(["delivered_at", "delivered_by"])

        elif old_status == ITEM_STATUS_DELIVERED and new_status != ITEM_STATUS_DELIVERED:
            item.delivered_at = None
            item.delivered_by = None
            update_fields.extend(["delivered_at", "delivered_by"])

        if new_status == ITEM_STATUS_AWAITING_SUPPLIER:
            item.supplier_sent_at = timezone.localdate()
            item.supplier_received_at = None
            update_fields.extend(["supplier_sent_at", "supplier_received_at"])

        elif new_status == ITEM_STATUS_RECEIVED_FROM_SUPPLIER:
            item.supplier_received_at = timezone.localdate()
            update_fields.append("supplier_received_at")

        elif new_status == ITEM_STATUS_CANCELLED:
            item.cancel_reason = description
            item.cancelled_at = timezone.now()
            item.cancelled_by = self.user
            update_fields.extend(["cancel_reason", "cancelled_at", "cancelled_by"])

        item.save(update_fields=update_fields)

        if new_status == ITEM_STATUS_CANCELLED:
            # قلم لغوشده از مبلغ سفارش کم می‌شود
            item.order.recalculate_total()
            item.order.update_payment_status()

        self._create_item_status_log(
            item=item,
            old_status=old_status,
            new_status=new_status,
            description=description,
        )

        sync_order_status(
            order=item.order,
            updated_by=self.user,
            create_log=True,
        )
        
        self._notify_transition(item, new_status, description)
        
        return item

    def send_to_workshop_queue(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_WORKSHOP_QUEUE,
            description=description,
        )

    def start_manufacturing(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_MANUFACTURING,
            description=description,
        )

    def register_supplier_order(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
            description=description,
            
        )

    def mark_sent_to_supplier(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_AWAITING_SUPPLIER,
            description=description,
        )

    def mark_received_from_supplier(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
            description=description,
        )

    def mark_ready_for_fitting(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_READY_FOR_FITTING,
            description=description,
        )

    def send_to_qc(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_QC_PENDING,
            description=description,
        )

    def approve_qc(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_QC_APPROVED,
            description=description,
        )

    def mark_ready(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_READY,
            description=description,
        )
    
    def mark_fitting_completed(self, item, description=""):
        return self.transition_item(item=item, new_status=ITEM_STATUS_FITTING_COMPLETED,
                                    description=description)

    def request_revision(self, item, description=""):
        return self.transition_item(item=item, new_status=ITEM_STATUS_NEEDS_REVISION,
                                    description=description)

    def cancel_item(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_CANCELLED,
            description=description,
        )

    def deliver_item(self, item, description="", delivered_at=None):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_DELIVERED,
            description=description,
            delivered_at=delivered_at,
        )

    def resume_manufacturing(self, item, description=""):
        return self.transition_item(
            item=item,
            new_status=ITEM_STATUS_MANUFACTURING,
            description=description,
        )

    def _notify_transition(self, item, new_status, description=""):
        order = item.order
        label = f'«{item.service.name}» — {order.patient.full_name}'
        reception_url = reverse('reception:patient-detail', args=[order.patient_id])
        workshop_url = reverse('workshop:order-detail', args=[order.id])

        if new_status == ITEM_STATUS_READY:
            notify_groups(
                ('Reception',), category='order', level='success',
                title='قلم آماده تحویل شد',
                message=f'{label} آماده تحویل به بیمار است.',
                url=reception_url, exclude_user=self.user,
            )
        elif new_status == ITEM_STATUS_CANCELLED:
            notify_groups(
                ('Reception',),category='order', level='danger',
                title='قلم لغو شد',
                message=f'{label} لغو شد. دلیل: {description[:150]}',
                url=reception_url, exclude_user=self.user,
            )
        elif new_status == ITEM_STATUS_WORKSHOP_QUEUE:
            notify_groups(
                ('Workshop',),category='order', level='info', title='قلم جدید در صف کارگاه',
                message=f'{label} به صف کارگاه اضافه شد.',
                url=workshop_url, exclude_user=self.user,
            )
        elif new_status == ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION:
            notify_groups(
                ('Workshop',), category='order', level='info',title='قلم جدید برای ثبت نزد تولیدکننده',
                message=f'{label} منتظر ثبت نزد تولیدکننده است.',
                url=workshop_url, exclude_user=self.user,
            )
    
    def _lock_item(self, item):
        return (
            OrderItem.objects.select_for_update()
            .select_related("order")
            .get(pk=item.pk)
        )

    def _validate_parent_order(self, item):
        if item.order.status in LOCKED_ORDER_STATUSES:
            raise LockedOrderError(
                "امکان تغییر وضعیت آیتم برای سفارش قفل‌شده وجود ندارد."
            )

    def _validate_payment(self, order):
        """ارسال به کارگاه/تولیدکننده فقط پس از ثبت حداقل یک پرداخت."""
        if order.total_price > 0 and order.total_paid <= 0:
            raise PaymentRequiredError(
                'تا زمانی که هیچ پرداختی (بیعانه) برای این سفارش ثبت نشده، '
                'ارسال اقلام به کارگاه یا تولیدکننده امکان‌پذیر نیست.'
            )

    def _validate_cancellation(self, item):
        if OrderInvoice.objects.filter(order=item.order).exists():
            raise InvalidWorkshopActionError(
                'برای این سفارش فاکتور صادر شده و لغو قلم مبلغ آن را تغییر می‌دهد؛ '
                'لغو قلم مجاز نیست.'
            )

    def _validate_transition(self, old_status, new_status):
        allowed_statuses = ITEM_STATUS_TRANSITIONS.get(old_status, set())

        if new_status not in allowed_statuses:
            labels = dict(OrderItem.ITEM_STATUS_CHOICES)
            raise InvalidItemTransitionError(
                f"تغییر وضعیت از «{labels.get(old_status, old_status)}» به "
                f"«{labels.get(new_status, new_status)}» مجاز نیست."
            )

    def _validate_status_matches_route(self, item, new_status):
        supplier_statuses = {
            ITEM_STATUS_PENDING_SUPPLIER_REGISTRATION,
            ITEM_STATUS_AWAITING_SUPPLIER,
            ITEM_STATUS_RECEIVED_FROM_SUPPLIER,
        }

        workshop_only_statuses = {
            ITEM_STATUS_WORKSHOP_QUEUE,
        }

        if new_status in supplier_statuses and item.send_to != SEND_TO_MANUFACTURER:
            raise InvalidWorkshopActionError(
                "این وضعیت فقط برای آیتم‌های ارسالی به تولیدکننده مجاز است."
            )

        if new_status in workshop_only_statuses and item.send_to != SEND_TO_WORKSHOP:
            raise InvalidWorkshopActionError(
                "این وضعیت فقط برای آیتم‌های کارگاهی مجاز است."
            )

    def _create_item_status_log(
        self,
        item,
        old_status,
        new_status,
        description,
    ):
        """
        Adapter for current WorkshopStatusLog.

        Keep this method as the only place that knows the current log model
        fields. Later we can replace it with WorkshopActivity.
        """

        try:
            from apps.workshop.models import WorkshopStatusLog
        except ImportError:
            return None

        order = item.order
        patient = getattr(order, "patient", None)

        if patient is None:
            raise WorkshopWorkflowError(
                f"بیمار مرتبط با سفارش #{order.pk} پیدا نشد و ثبت لاگ امکان‌پذیر نیست."
            )

        log_data = {
            "patient": patient,
            "order": order,
            "item": item,
            "action": WorkshopStatusLog.ACTION_STATUS_CHANGE,
            "created_by": self.user,
            "old_status": old_status,
            "new_status": new_status,
            "description": description or "وضعیت آیتم سفارش تغییر کرد.",
        }

        return WorkshopStatusLog.objects.create(**log_data)
