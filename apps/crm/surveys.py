# apps/crm/surveys.py
"""دعوت‌نامه‌ی نظرسنجی با لینک یک‌بارمصرف."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.calls.services import queue_sms_commands

from .followups import (LOW_SCORE, FollowUpError, complete_followup, create_followup)
from .messaging import clinic_name, render_text
from .models import FollowUp, MessageTemplate, SatisfactionResponse, SurveyInvite
from .phones import normalize_phone
from .services import log_event

TEMPLATE_KEY = 'satisfaction_survey'
DEFAULT_BODY = ('{name} عزیز، از اینکه {clinic} را انتخاب کردید سپاسگزاریم. '
                'لطفاً با چند ثانیه وقت، نظرتان را درباره‌ی خدمات ما ثبت کنید: {link}')
EXPIRE_DAYS = 14
RESEND_GAP_HOURS = 24


class SurveyError(Exception):
    """code: not_found | used | expired | invalid"""

    def __init__(self, code, message=''):
        super().__init__(message or code)
        self.code = code


def build_url(token):
    base = getattr(settings, 'CRM_PUBLIC_BASE_URL', '').rstrip('/')
    return f'{base}{reverse("crm:survey", args=[token])}'


def _body(patient, token):
    tpl = MessageTemplate.objects.filter(key=TEMPLATE_KEY, is_active=True).first()
    return render_text(tpl.body if tpl else DEFAULT_BODY, {
        'name': patient.first_name or 'مراجع گرامی',
        'clinic': clinic_name(),
        'link': build_url(token),
    })


def send_invite(fu, user=None, expire_days=EXPIRE_DAYS):
    """برای یک پیگیری رضایت‌سنجی باز، لینک می‌سازد و پیامک را در صف می‌گذارد."""
    if fu.reason != 'satisfaction' or fu.status != FollowUp.STATUS_OPEN:
        raise FollowUpError('فقط برای پیگیری باز «رضایت‌سنجی» می‌توان پیامک نظرسنجی فرستاد.')
    if not fu.patient_id:
        raise FollowUpError('این پیگیری به پرونده وصل نیست.')

    phone = (fu.patient.phone or '').strip()
    if len(normalize_phone(phone)) < 10:
        raise FollowUpError('شماره‌ی تلفن مراجع معتبر نیست.')

    now = timezone.now()
    if SurveyInvite.objects.filter(
            followup=fu, used_at__isnull=True, expires_at__gt=now,
            created_at__gte=now - timedelta(hours=RESEND_GAP_HOURS)).exists():
        raise FollowUpError('پیامک نظرسنجی کمتر از ۲۴ ساعت پیش برای این مراجع فرستاده شده است.')

    with transaction.atomic():
        invite = SurveyInvite.objects.create(
            patient=fu.patient, order=fu.order, followup=fu, phone=phone,
            expires_at=now + timedelta(days=expire_days),
            created_by=user if (user and getattr(user, 'is_authenticated', False)) else None)
        body = _body(fu.patient, invite.token)
        queue_sms_commands([phone], body)
        log_event(
            event_type='sms_out', patient=fu.patient, order=fu.order, user=user,
            use_current_user=False, title='پیامک لینک نظرسنجی ارسال شد',
            description=f'به: {phone}', dedupe_key=f'survey:{invite.pk}',
            data={'invite_id': invite.pk, 'auto': user is None})
    return invite


def get_invite(token):
    return SurveyInvite.objects.select_related('patient').filter(token=token).first()


def invite_state(invite):
    if invite is None:
        return 'invalid'
    if invite.used_at:
        return 'used'
    if invite.is_expired:
        return 'expired'
    return 'ok'


@transaction.atomic
def submit(token, score, comment=''):
    invite = (SurveyInvite.objects.select_for_update(of=('self',))
              .select_related('patient', 'followup').filter(token=token).first())
    if invite is None:
        raise SurveyError('not_found')
    if invite.used_at:
        raise SurveyError('used')
    if invite.is_expired:
        raise SurveyError('expired')
    try:
        score = int(str(score).strip())
    except ValueError:
        raise SurveyError('invalid', 'نمره را انتخاب کنید.')
    if not 1 <= score <= 5:
        raise SurveyError('invalid', 'نمره را انتخاب کنید.')

    data = {'score': score, 'channel': 'link', 'comment': (comment or '').strip()[:1000]}
    fu = invite.followup
    already = fu is not None and SatisfactionResponse.objects.filter(followup=fu).exists()
    if already:
        raise SurveyError('used')

    done = False
    if fu is not None and fu.status == FollowUp.STATUS_OPEN:
        try:
            with transaction.atomic():
                complete_followup(fu.pk, user=None, satisfaction=data,
                                  result_note='پاسخ مراجع از طریق لینک پیامکی')
            done = True
        except FollowUpError:
            done = False
    if not done:
        _standalone(invite, data)

    invite.used_at = timezone.now()
    invite.save(update_fields=['used_at'])
    return invite


def _standalone(invite, data):
    """پیگیری بسته شده/حذف شده؛ نمره مستقل ثبت می‌شود."""
    SatisfactionResponse.objects.create(
        patient=invite.patient, order=invite.order, score=data['score'],
        comment=data['comment'], channel='link')
    log_event(event_type='satisfaction_recorded', patient=invite.patient, order=invite.order,
              use_current_user=False, title=f'رضایت‌سنجی: {data["score"]} از ۵',
              description=data['comment'])
    if data['score'] <= LOW_SCORE:
        create_followup(
            reason='complaint', due_date=timezone.localdate(), patient=invite.patient,
            order=invite.order, priority=FollowUp.PRIORITY_HIGH, source=FollowUp.SOURCE_AUTO,
            auto_key=f'low_score_invite:{invite.pk}',
            description=f'مراجع در رضایت‌سنجی نمره‌ی {data["score"]} از ۵ داد.'
                        + (f'\nنظر مراجع: {data["comment"]}' if data['comment'] else ''))