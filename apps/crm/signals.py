# apps/crm/signals.py
"""
اتصال رویدادهای خودکار به پرونده. همه‌چیز از طریق سیگنال مدل‌ها انجام می‌شود تا نیازی به
دست‌زدن به منطق پذیرش/کارگاه/نوبت نباشد. هر هندلر داخل _safe است: خطای CRM هرگز
جریان اصلی را خراب نمی‌کند.
"""
import logging
from functools import wraps

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from apps.appointments.models.appointment import AppointmentLog
from apps.calls.models import CallLog, SmsLog
from apps.reception.models import (
    Document, Examination, Order, OrderInvoice, Patient, Payment,
)
from apps.workshop.models import WorkshopStatusLog

from . import builders, rules
from .services import adopt_orphan_events, log_event

logger = logging.getLogger(__name__)


def _safe(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception('crm signal failed: %s', fn.__name__)
    return wrapper


# ───────── پرونده ─────────

@receiver(pre_save, sender=Patient)
@_safe
def patient_pre_save(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._crm_old = None
    if raw or not instance.pk:
        return
    if update_fields is not None and not (set(update_fields) & set(builders.PATIENT_TRACKED)):
        return
    instance._crm_old = (sender.objects.filter(pk=instance.pk)
                         .values(*builders.PATIENT_TRACKED).first())


@receiver(post_save, sender=Patient)
@_safe
def patient_post_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        log_event(**builders.patient_created(instance))
        adopt_orphan_events(instance)
        return
    for kw in builders.patient_changes(instance, getattr(instance, '_crm_old', None)):
        log_event(**kw)


@receiver(post_save, sender=Document)
@_safe
def document_post_save(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        log_event(**builders.document_uploaded(instance))


# ───────── معاینه ─────────

@receiver(post_save, sender=Examination)
@_safe
def exam_post_save(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    if created:
        log_event(**builders.exam_created(instance))
    elif update_fields is None:       # ذخیره‌های جزئی (مثل prescription بعد از ایجاد) رویداد نیستند
        log_event(**builders.exam_updated(instance))


# ───────── سفارش ─────────

@receiver(pre_save, sender=Order)
@_safe
def order_pre_save(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._crm_old_status = None
    if raw or not instance.pk:
        return
    if update_fields is not None and 'status' not in update_fields:
        return
    instance._crm_old_status = (sender.objects.filter(pk=instance.pk)
                                .values_list('status', flat=True).first())


def _schedule_order_created(order_id, occurred_at):
    @_safe
    def run():
        order = (Order.objects.prefetch_related('items__service').get(pk=order_id))
        log_event(**builders.order_created(order, occurred_at=occurred_at))
    # بعد از commit: اقلام و مبلغ نهایی سفارش در ویزارد تازه ذخیره شده‌اند
    transaction.on_commit(run)


@receiver(post_save, sender=Order)
@_safe
def order_post_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        if instance.status != 'draft':
            _schedule_order_created(instance.pk, timezone.now())
        return
    old = getattr(instance, '_crm_old_status', None)
    new = instance.status
    if not old or old == new:
        return
    if old == 'draft':
        _schedule_order_created(instance.pk, timezone.now())
        return
    kw = builders.order_status_event(instance, new)
    if kw:
        log_event(**kw)
    if new == 'ready':
        rules.ready_delivery_for(instance)
    elif new == 'delivered':
        rules.satisfaction_for(instance)


# ───────── مالی ─────────

@receiver(pre_save, sender=Payment)
@_safe
def payment_pre_save(sender, instance, raw=False, **kwargs):
    instance._crm_old_amount = None
    if raw or not instance.pk:
        return
    instance._crm_old_amount = (sender.objects.filter(pk=instance.pk)
                                .values_list('amount', flat=True).first())


@receiver(post_save, sender=Payment)
@_safe
def payment_post_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        log_event(**builders.payment_added(instance))
        return
    old = getattr(instance, '_crm_old_amount', None)
    if old is not None and old != instance.amount:
        log_event(**builders.payment_edited(instance, old))


@receiver(post_delete, sender=Payment)
@_safe
def payment_post_delete(sender, instance, **kwargs):
    log_event(**builders.payment_deleted(instance))


@receiver(post_save, sender=OrderInvoice)
@_safe
def invoice_post_save(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        log_event(**builders.invoice_issued(instance))


# ───────── کارگاه ─────────

@receiver(post_save, sender=WorkshopStatusLog)
@_safe
def workshop_log_post_save(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    kw = builders.workshop_log(instance)
    if kw:
        log_event(**kw)


# ───────── نوبت ─────────

@receiver(post_save, sender=AppointmentLog)
@_safe
def appointment_log_post_save(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    log_event(**builders.appointment_log(instance))
    st = (instance.changes or {}).get('status')
    if isinstance(st, dict) and st.get('new') == 'no_show' and instance.appointment_id:
        rules.no_show_for(instance.appointment)


# ───────── تماس و پیامک گوشی ─────────

@receiver(post_save, sender=CallLog)
@_safe
def call_log_post_save(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    kw = builders.call_log(instance)
    if kw:
        log_event(**kw)


@receiver(post_save, sender=SmsLog)
@_safe
def sms_log_post_save(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    kw = builders.sms_log(instance)
    if kw:
        log_event(**kw)

from apps.reception.models.visit import VisitFee

@receiver(post_save, sender=VisitFee)
@_safe
def visit_fee_post_save(sender, instance, raw=False, **kwargs):
    if not raw and instance.status in ('paid', 'waived'):
        log_event(**builders.visit_fee_event(instance))