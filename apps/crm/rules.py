# apps/crm/rules.py
"""
قوانین پیگیری خودکار. هر پیگیری با auto_key یکتا ساخته می‌شود؛ پس هر چند بار اجرا شود
تکراری نمی‌سازد و پیگیری‌ای که کاربر بسته یا لغو کرده دوباره باز نمی‌شود.

تنظیمات (settings.py):
    CRM_AUTO_FOLLOWUPS_ENABLED = True            # کلید اصلی؛ پیش‌فرض False
    CRM_AUTO_FOLLOWUPS = {                       # اختیاری
        'lookback_days': 21,
        'post_exam': {'enabled': True, 'days': 3},
        'satisfaction': {'days': 14},
        'payment': {'enabled': False},
    }
"""
import logging
from datetime import timedelta

import jdatetime
from django.conf import settings
from django.db.models import DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.reception.models import Examination, Order

from . import builders
from .followups import FollowUpError, complete_followup, create_followup
from .models import FollowUp

logger = logging.getLogger(__name__)

DEFAULTS = {
    'lookback_days': 21,
    'no_show': {'enabled': True},
    'post_exam': {'enabled': True, 'days': 3},
    'ready_delivery': {'enabled': True},
    'satisfaction': {'enabled': True, 'days': 14},
    'payment': {'enabled': True, 'days': 3},
}
ACTIVE_APPT = ['scheduled', 'confirmed', 'waiting', 'completed']
PENDING_DELIVERY_APPT = ['scheduled', 'confirmed', 'waiting']


def master_enabled():
    return bool(getattr(settings, 'CRM_AUTO_FOLLOWUPS_ENABLED', False))


def rule_cfg(name):
    cfg = dict(DEFAULTS[name])
    cfg.update((getattr(settings, 'CRM_AUTO_FOLLOWUPS', {}) or {}).get(name, {}))
    return cfg


def active(name):
    return master_enabled() and rule_cfg(name).get('enabled', True)


def lookback_days():
    return int((getattr(settings, 'CRM_AUTO_FOLLOWUPS', {}) or {}).get(
        'lookback_days', DEFAULTS['lookback_days']))


def _jtoday():
    return jdatetime.date.fromgregorian(date=timezone.localdate())


def _ensure(key, **kw):
    """True اگر پیگیری جدید ساخته شد."""
    if FollowUp.objects.filter(auto_key=key).exists():
        return False
    try:
        create_followup(source=FollowUp.SOURCE_AUTO, auto_key=key, **kw)
    except FollowUpError:
        return False
    return True


def has_delivery_appointment(patient_id):
    return Appointment.objects.filter(
        patient_id=patient_id, appointment_type='delivery',
        status__in=PENDING_DELIVERY_APPT, date__gte=_jtoday()).exists()


def exam_has_order(exam):
    qs = Order.objects.filter(patient_id=exam.patient_id).exclude(status='cancelled')
    if qs.filter(examination=exam).filter(
            Q(measurement_status__in=['requested', 'completed']) | ~Q(status='draft')).exists():
        return True
    return qs.filter(created_at__gte=exam.exam_date).exclude(status='draft').exists()


# ───────────── ساخت پیگیری (تکی؛ هم از سیگنال و هم از اسکن) ─────────────

def no_show_for(appt):
    if not active('no_show') or appt.status != 'no_show':
        return False
    when = builders._when(appt.date, appt.start_time)
    return _ensure(
        f'no_show:{appt.pk}', reason='no_show', due_date=timezone.localdate(),
        patient=appt.patient, appointment=appt, description=f'عدم حضور در نوبت {when}',
        contact_name='' if appt.patient_id else appt.display_name,
        contact_phone='' if appt.patient_id else appt.display_phone_1)


def ready_delivery_for(order):
    if not active('ready_delivery') or order.status != 'ready':
        return False
    if has_delivery_appointment(order.patient_id):
        return False
    return _ensure(
        f'ready_delivery:{order.pk}', reason='ready_delivery', due_date=timezone.localdate(),
        patient=order.patient, order=order,
        description=f'سفارش #{builders.fa(order.pk)} آماده تحویل است؛ برای تحویل با مراجع هماهنگ شود.')


def satisfaction_for(order):
    if not active('satisfaction') or order.status != 'delivered' or not order.delivered_at:
        return False
    days = int(rule_cfg('satisfaction').get('days', 14))
    due = max(timezone.localdate(), order.delivered_at + timedelta(days=days))
    return _ensure(
        f'satisfaction:{order.pk}', reason='satisfaction', due_date=due,
        patient=order.patient, order=order,
        description=f'رضایت‌سنجی پس از تحویل سفارش #{builders.fa(order.pk)}')


# ───────────── اسکن‌ها ─────────────

def scan_no_show():
    since = _jtoday() - timedelta(days=lookback_days())
    qs = Appointment.objects.filter(status='no_show', date__gte=since).select_related('patient')
    return sum(1 for a in qs if no_show_for(a))


def scan_post_exam():
    now = timezone.now()
    days = int(rule_cfg('post_exam').get('days', 3))
    qs = (Examination.objects
          .filter(exam_date__gte=now - timedelta(days=lookback_days()),
                  exam_date__lte=now - timedelta(days=1))
          .exclude(prescription_services__isnull=True).select_related('patient'))
    created = 0
    for exam in qs:
        if not exam.prescription_services or exam_has_order(exam):
            continue
        exam_day = timezone.localtime(exam.exam_date).date()
        due = max(timezone.localdate(), exam_day + timedelta(days=days))
        if _ensure(f'post_exam:{exam.pk}', reason='post_exam', due_date=due, patient=exam.patient,
                   description='معاینه و تجویز انجام شده ولی هنوز سفارشی ثبت نشده است.'):
            created += 1
    return created


def scan_ready_delivery():
    since = timezone.now() - timedelta(days=lookback_days())
    qs = Order.objects.filter(status='ready', updated_at__gte=since).select_related('patient')
    return sum(1 for o in qs if ready_delivery_for(o))


def scan_satisfaction():
    since = timezone.localdate() - timedelta(days=lookback_days() + 14)
    qs = Order.objects.filter(status='delivered', delivered_at__gte=since).select_related('patient')
    return sum(1 for o in qs if satisfaction_for(o))


def scan_payment():
    today = timezone.localdate()
    days = int(rule_cfg('payment').get('days', 3))
    qs = (Order.objects
          .filter(status='delivered', total_price__gt=0,
                  delivered_at__gte=today - timedelta(days=lookback_days() + days),
                  delivered_at__lte=today - timedelta(days=days))
          .annotate(paid=Coalesce(Sum('payments__amount'), Value(0),
                                  output_field=DecimalField(max_digits=14, decimal_places=2)))
          .filter(total_price__gt=F('paid')).select_related('patient'))
    created = 0
    for o in qs:
        remaining = o.total_price - o.paid
        if _ensure(f'payment:{o.pk}', reason='payment', due_date=today, patient=o.patient, order=o,
                   description=f'سفارش #{builders.fa(o.pk)} تحویل شده ولی {builders.money(remaining)} تومان مانده تسویه نشده است.'):
            created += 1
    return created


# ───────────── بستن خودکار پیگیری‌های بی‌اثر ─────────────

def _stale_reason(fu):
    if fu.reason == 'no_show':
        appt = fu.appointment
        if appt and appt.status != 'no_show':
            return 'وضعیت نوبت دیگر «عدم حضور» نیست.'
        if appt and fu.patient_id and Appointment.objects.filter(
                patient_id=fu.patient_id, date__gt=appt.date, status__in=ACTIVE_APPT).exists():
            return 'نوبت جدیدی برای مراجع ثبت شده است.'
    elif fu.reason == 'post_exam':
        try:
            exam = Examination.objects.filter(pk=int((fu.auto_key or '').split(':')[1])).first()
        except (IndexError, ValueError):
            return None
        if exam is None:
            return 'معاینه حذف شده است.'
        if exam_has_order(exam):
            return 'سفارش ثبت شده است.'
    elif fu.reason == 'ready_delivery':
        o = fu.order
        if o is None:
            return None
        if o.status == 'delivered':
            return 'سفارش تحویل شد.'
        if o.status == 'cancelled':
            return 'سفارش لغو شد.'
        if o.status != 'ready':
            return 'سفارش دیگر آماده تحویل نیست.'
        if has_delivery_appointment(o.patient_id):
            return 'نوبت تحویل ثبت شده است.'
    elif fu.reason == 'payment':
        o = fu.order
        if o is not None and (o.status == 'cancelled' or o.remaining_amount <= 0):
            return 'مانده سفارش تسویه شد.'
    return None


def close_stale():
    closed = 0
    for fu in FollowUp.objects.filter(status=FollowUp.STATUS_OPEN, source=FollowUp.SOURCE_AUTO
                                      ).select_related('appointment', 'order'):
        note = _stale_reason(fu)
        if not note:
            continue
        try:
            complete_followup(fu.pk, user=None, result_note=f'(بسته‌شدن خودکار) {note}')
            closed += 1
        except FollowUpError:
            pass
    return closed


SCANS = [('no_show', scan_no_show), ('post_exam', scan_post_exam),
         ('ready_delivery', scan_ready_delivery), ('satisfaction', scan_satisfaction),
         ('payment', scan_payment)]


def run_all(only=None):
    """همه‌ی قوانین را اجرا می‌کند. -> دیکشنری شمارش، یا None اگر کلید اصلی خاموش است."""
    if not master_enabled():
        return None
    result = {}
    for name, fn in SCANS:
        if only and name not in only:
            continue
        if not active(name):
            continue
        try:
            result[name] = fn()
        except Exception:
            logger.exception('crm rule failed: %s', name)
            result[name] = -1
    if not only:
        try:
            result['closed'] = close_stale()
        except Exception:
            logger.exception('crm close_stale failed')
            result['closed'] = -1
    return result
