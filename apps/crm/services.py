# apps/crm/services.py
import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .middleware import get_current_user
from .models import EVENT_TYPES, PatientEvent
from .phones import match_phone, normalize_phone

logger = logging.getLogger(__name__)

_FA_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def _pk(obj, explicit):
    return explicit if explicit is not None else (obj.pk if obj is not None else None)


def _resolve_user_id(user, user_id, source, fallback=True):
    if user_id is not None:
        return user_id
    if user is None and fallback and source != PatientEvent.SOURCE_PHONE_SYNC:
        user = get_current_user()
    if user is not None and getattr(user, 'is_authenticated', False):
        return user.pk
    return None


def log_event(*, event_type, patient=None, patient_id=None, appointment=None, appointment_id=None,
              order=None, order_id=None, title='', description='', user=None, user_id=None,
              occurred_at=None, source=PatientEvent.SOURCE_SYSTEM, contact_phone='',
              spoke_with='', data=None, dedupe_key=None, needs_review=False,
              use_current_user=True, raise_errors=False):
    """
    ثبت یک رویداد روی پرونده.

    - اگر user/user_id داده نشود، کاربر جاری درخواست (middleware) استفاده می‌شود.
    - رویدادهای خودکار (raise_errors=False) هرگز جریان اصلی را خراب نمی‌کنند.
    - با dedupe_key ثبت تکراری انجام نمی‌شود.
    """
    if event_type not in EVENT_TYPES:
        raise ValueError(f'نوع رویداد ناشناخته: {event_type}')

    try:
        with transaction.atomic():
            if dedupe_key:
                existing = PatientEvent.objects.filter(dedupe_key=dedupe_key).first()
                if existing:
                    return existing
            return PatientEvent.objects.create(
                event_type=event_type,
                patient_id=_pk(patient, patient_id),
                appointment_id=_pk(appointment, appointment_id),
                order_id=_pk(order, order_id),
                title=title,
                description=description or '',
                occurred_at=occurred_at or timezone.now(),
                created_by_id=_resolve_user_id(user, user_id, source, use_current_user),
                source=source,
                contact_phone=normalize_phone(contact_phone),
                spoke_with=spoke_with or '',
                data=data or {},
                dedupe_key=dedupe_key,
                needs_review=needs_review,
            )
    except Exception:
        if raise_errors:
            raise
        logger.exception('crm.log_event failed (%s)', event_type)
        return None


def instance_from_kwargs(**kw):
    """ساخت PatientEvent ذخیره‌نشده از خروجی builders (برای bulk_create در backfill)."""
    meta = EVENT_TYPES[kw['event_type']]
    return PatientEvent(
        event_type=kw['event_type'],
        category=meta[1],
        title=kw.get('title') or meta[0],
        description=kw.get('description') or '',
        patient_id=kw.get('patient_id'),
        appointment_id=kw.get('appointment_id'),
        order_id=kw.get('order_id'),
        created_by_id=kw.get('user_id'),
        occurred_at=kw.get('occurred_at') or timezone.now(),
        source=kw.get('source', PatientEvent.SOURCE_SYSTEM),
        contact_phone=normalize_phone(kw.get('contact_phone', '')),
        spoke_with=kw.get('spoke_with', ''),
        data=kw.get('data') or {},
        dedupe_key=kw.get('dedupe_key'),
        needs_review=kw.get('needs_review', False),
    )


def adopt_orphan_events(patient):
    """
    رویدادهای نوبتِ بدون پرونده (مثلاً نوبت «بیمار جدید») را وقتی پرونده ساخته شد به آن وصل می‌کند.
    فقط وقتی شماره نوبت دقیقاً (unique) به همین پرونده تعلق دارد؛ شماره مشترک (کودک/والدین)
    هرگز خودکار وصل نمی‌شود.
    """
    phones = {normalize_phone(patient.phone), normalize_phone(patient.alternative_phone)} - {''}
    if not phones:
        return 0

    cond = Q()
    for ph in phones:
        tail = ph[-10:]
        for t in {tail, tail.translate(_FA_DIGITS)}:
            cond |= Q(appointment__phone_number_1__contains=t) | Q(appointment__phone_number_2__contains=t)

    orphans = (PatientEvent.objects
               .filter(patient__isnull=True, appointment__isnull=False)
               .filter(cond).select_related('appointment'))

    cache, adopt_ids = {}, []
    for ev in orphans:
        appt = ev.appointment
        for raw in (appt.phone_number_1, appt.phone_number_2):
            ph = normalize_phone(raw)
            if ph not in phones:
                continue
            if ph not in cache:
                m = match_phone(ph)
                cache[ph] = (m.status == 'unique' and m.patients[0].pk == patient.pk)
            if cache[ph]:
                adopt_ids.append(ev.pk)
                break

    if adopt_ids:
        PatientEvent.objects.filter(pk__in=adopt_ids).update(patient=patient)
        appt_ids = set(PatientEvent.objects.filter(pk__in=adopt_ids)
                       .values_list('appointment_id', flat=True))
        from .models import FollowUp
        FollowUp.objects.filter(patient__isnull=True, appointment_id__in=appt_ids).update(patient=patient)
    return len(adopt_ids)
