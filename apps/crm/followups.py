# apps/crm/followups.py
"""منطق پیگیری‌ها. همه تغییرها از اینجا رد می‌شوند تا رویداد خط زمانی همیشه ثبت شود."""
from datetime import date

import jdatetime
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import FOLLOWUP_REASONS, FollowUp, SatisfactionResponse
from .services import log_event
from django.urls import reverse
from apps.core.notifications import notify_users
from datetime import timedelta


_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


class FollowUpError(ValueError):
    """خطای قابل‌نمایش به کاربر."""


def assignable_users():
    q = Q(is_superuser=True)
    for g in ('Reception', 'Examiner'):
        q |= Q(groups__name__iexact=g)
    return (get_user_model().objects.filter(q, is_active=True).distinct()
            .order_by('first_name', 'last_name', 'username'))


def user_label(user):
    return (user.get_full_name() or user.username) if user else ''


def _j(d):
    return jdatetime.date.fromgregorian(date=d).strftime('%Y/%m/%d').translate(_FA)


def _log(fu, event_type, user, title, description=''):
    if not (fu.patient_id or fu.appointment_id):
        return
    log_event(event_type=event_type, patient_id=fu.patient_id, appointment_id=fu.appointment_id,
              order_id=fu.order_id, user=user, use_current_user=False,
              title=title, description=description,
              data={'followup_id': fu.pk, 'reason': fu.reason})


@transaction.atomic
def create_followup(*, reason, due_date, patient=None, user=None, description='',
                    assigned_to=None, priority=FollowUp.PRIORITY_NORMAL, appointment=None,
                    order=None, source=FollowUp.SOURCE_MANUAL, auto_key=None,
                    contact_name='', contact_phone=''):
    if reason not in FOLLOWUP_REASONS:
        raise FollowUpError('دلیل پیگیری معتبر نیست.')
    if patient is None and not (contact_name or contact_phone):
        raise FollowUpError('پیگیری باید به یک پرونده یا یک مخاطب وصل باشد.')
    if not isinstance(due_date, date):
        raise FollowUpError('سررسید معتبر نیست.')
    if auto_key:
        existing = FollowUp.objects.filter(auto_key=auto_key).first()
        if existing:
            return existing

    fu = FollowUp.objects.create(
        patient=patient, appointment=appointment, order=order, reason=reason,
        description=(description or '').strip()[:1000], due_date=due_date,
        priority=priority if priority in (FollowUp.PRIORITY_NORMAL, FollowUp.PRIORITY_HIGH)
        else FollowUp.PRIORITY_NORMAL,
        assigned_to=assigned_to, source=source, auto_key=auto_key,
        contact_name=contact_name, contact_phone=contact_phone,
        created_by=user if (user and getattr(user, 'is_authenticated', False)) else None,
    )
    lines = [f'سررسید: {_j(due_date)}']
    if assigned_to:
        lines.append(f'مسئول: {user_label(assigned_to)}')
    if fu.description:
        lines.append(fu.description)
    _log(fu, 'followup_created', user, f'پیگیری: {fu.reason_label}', '\n'.join(lines))
    if assigned_to and assigned_to != user and source == FollowUp.SOURCE_MANUAL:
        notify_users([assigned_to], title='پیگیری جدید به شما سپرده شد',
                     message=f'{fu.reason_label} — {fu.display_name} (سررسید {_j(due_date)})',
                     url=reverse('crm:followup-list') + '?assignee=me',
                     category='followup', level='info')
    return fu


def _lock_open(pk):
    try:
        fu = FollowUp.objects.select_for_update(of=('self',)).get(pk=pk)
    except FollowUp.DoesNotExist:
        raise FollowUpError('این پیگیری پیدا نشد.')
    if fu.status != FollowUp.STATUS_OPEN:
        raise FollowUpError('این پیگیری قبلاً بسته شده است.')
    return fu


def _close(fu, status, user, note):
    fu.status = status
    fu.result_note = (note or '').strip()[:1000]
    fu.completed_at = timezone.now()
    fu.completed_by = user if (user and getattr(user, 'is_authenticated', False)) else None
    fu.save(update_fields=['status', 'result_note', 'completed_at', 'completed_by'])

LOW_SCORE = 2
_CHANNELS = dict(SatisfactionResponse.CHANNEL_CHOICES)


def _clean_satisfaction(fu, data):
    """None اگر نمره‌ای ثبت نشده یا پیگیری از نوع رضایت‌سنجی نیست؛ وگرنه دیکشنری معتبر."""
    if not data or fu.reason != 'satisfaction':
        return None
    raw = str(data.get('score') or '').strip()
    if not raw:
        return None
    try:
        score = int(raw)
    except ValueError:
        raise FollowUpError('نمره معتبر نیست.')
    if not 1 <= score <= 5:
        raise FollowUpError('نمره باید بین ۱ تا ۵ باشد.')
    if fu.patient_id is None:
        raise FollowUpError('این پیگیری به پرونده وصل نیست و نمره قابل ثبت نیست.')
    channel = data.get('channel') if data.get('channel') in _CHANNELS else 'call'
    return {'score': score, 'channel': channel, 'comment': (data.get('comment') or '').strip()[:1000]}


def _record_satisfaction(fu, data, user):
    resp = SatisfactionResponse.objects.create(
        patient=fu.patient, order=fu.order, followup=fu, score=data['score'],
        comment=data['comment'], channel=data['channel'],
        created_by=user if (user and getattr(user, 'is_authenticated', False)) else None)
    _log(fu, 'satisfaction_recorded', user,
         f'رضایت‌سنجی: {data["score"]} از ۵'.translate(_FA), data['comment'])
    if data['score'] <= LOW_SCORE:
        create_followup(
            reason='complaint', due_date=timezone.localdate(), patient=fu.patient, user=user,
            order=fu.order, priority=FollowUp.PRIORITY_HIGH, source=FollowUp.SOURCE_AUTO,
            auto_key=f'low_score:{fu.pk}',
            description=f'مراجع در رضایت‌سنجی نمره‌ی {data["score"]} از ۵ داد.'.translate(_FA)
                        + (f'\nنظر مراجع: {data["comment"]}' if data['comment'] else ''))
    return resp

@transaction.atomic
def complete_followup(pk, *, user, result_note='', next_due=None, next_reason=None,
                      satisfaction=None):
    """بستن پیگیری با نتیجه؛ در صورت نیاز پیگیری بعدی را همان‌جا می‌سازد. -> (fu, next_fu|None)"""
    fu = _lock_open(pk)
    if next_due is not None and next_due < timezone.localdate():
        raise FollowUpError('تاریخ پیگیری بعدی نباید گذشته باشد.')
    score_data = _clean_satisfaction(fu, satisfaction)      # قبل از بستن اعتبارسنجی می‌شود
    _close(fu, FollowUp.STATUS_DONE, user, result_note)

    nxt = None
    if next_due is not None:
        nxt = create_followup(
            reason=next_reason if next_reason in FOLLOWUP_REASONS else fu.reason,
            due_date=next_due, patient=fu.patient, user=user, assigned_to=fu.assigned_to,
            priority=fu.priority, appointment=fu.appointment, order=fu.order,
            contact_name=fu.contact_name, contact_phone=fu.contact_phone)

    if score_data:
        _record_satisfaction(fu, score_data, user)

    lines = [fu.result_note] if fu.result_note else []
    if score_data:
        lines.insert(0, f'نمره‌ی رضایت: {score_data["score"]} از ۵'.translate(_FA))
    if nxt:
        lines.append(f'پیگیری بعدی: {nxt.reason_label} — {_j(nxt.due_date)}')
    _log(fu, 'followup_done', user, f'پیگیری انجام شد: {fu.reason_label}', '\n'.join(lines))
    return fu, nxt


@transaction.atomic
def snooze_followup(pk, *, user, new_due):
    fu = _lock_open(pk)
    if new_due < timezone.localdate():
        raise FollowUpError('تاریخ جدید نباید گذشته باشد.')
    old = fu.due_date
    if new_due == old:
        raise FollowUpError('سررسید جدید با سررسید فعلی یکی است.')
    fu.due_date = new_due
    fu.snooze_count += 1
    fu.save(update_fields=['due_date', 'snooze_count'])
    _log(fu, 'followup_snoozed', user, f'تعویق پیگیری: {fu.reason_label}',
         f'{_j(old)} ← {_j(new_due)}')
    return fu


@transaction.atomic
def cancel_followup(pk, *, user, note=''):
    fu = _lock_open(pk)
    _close(fu, FollowUp.STATUS_CANCELLED, user, note)
    _log(fu, 'followup_cancelled', user, f'پیگیری لغو شد: {fu.reason_label}', fu.result_note)
    return fu


def sync_next_exam_followup(exam, user=None):
    """یادآور خودکار: دو هفته قبل از موعد حدودی معاینه بعدی."""
    key = f'next_exam:{exam.pk}'
    old = FollowUp.objects.filter(auto_key=key, status=FollowUp.STATUS_OPEN).first()

    if not exam.next_visit_months:
        if old:
            cancel_followup(old.pk, user=user, note='زمان معاینه بعدی حذف شد')
        return

    due = max(timezone.localdate(), exam.next_visit_date - timedelta(days=14))
    if old:
        if old.due_date != due:
            old.due_date = due
            old.save(update_fields=['due_date'])
        return
    if FollowUp.objects.filter(auto_key=key).exists():   # قبلاً بسته شده؛ دوباره باز نکن
        return
    create_followup(
        reason='next_exam', due_date=due, patient=exam.patient, user=user,
        source=FollowUp.SOURCE_AUTO, auto_key=key,
        description=f'معاینه بعدی {exam.next_visit_label}؛ برای هماهنگی نوبت تماس بگیرید.')