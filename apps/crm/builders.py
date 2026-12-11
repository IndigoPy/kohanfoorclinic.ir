# apps/crm/builders.py
"""
سازنده‌های رویداد: از روی یک رکورد (پرونده، سفارش، پرداخت، لاگ کارگاه، لاگ نوبت، ...)
دیکشنری آرگومان‌های log_event را می‌سازند. هم سیگنال‌های زنده و هم دستور backfill از همین
توابع استفاده می‌کنند تا خروجی یکسان و dedupe_keyها هماهنگ باشد.
"""
from datetime import timedelta

from apps.appointments.models.choices import AppointmentStatus, AppointmentType
from apps.reception.models import Patient

_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def fa(value):
    return str(value).translate(_FA)


def money(value):
    try:
        return fa('{:,}'.format(int(float(value))))
    except (ValueError, TypeError):
        return fa(value)


def _norm(v):
    return '' if v in (None, '') else str(v)


def _short(text, n=300):
    text = (text or '').strip()
    return text if len(text) <= n else text[:n] + '…'


# ───────────────────────── پرونده ─────────────────────────

PATIENT_FIELDS = {
    'case_number': 'شماره پرونده', 'first_name': 'نام', 'last_name': 'نام خانوادگی',
    'phone': 'تلفن', 'alternative_phone': 'تلفن دوم', 'national_id': 'کد ملی',
    'birth_date': 'تاریخ تولد', 'gender': 'جنسیت', 'foot_size': 'سایز پا',
    'height': 'قد', 'weight': 'وزن', 'referrer': 'معرف', 'visit_reason': 'علت مراجعه',
    'underlying_diseases': 'بیماری‌های زمینه‌ای', 'orthotic_history': 'سوابق ارتوتیک',
    'city': 'شهر', 'neighborhood': 'محله', 'reception_notes': 'یادداشت پذیرش',
    'patient_class': 'رده‌بندی رفتاری', 'admission_date': 'تاریخ پذیرش',
}
PATIENT_SHOW_VALUES = {'phone', 'alternative_phone', 'case_number', 'patient_class'}
PATIENT_TRACKED = list(PATIENT_FIELDS) + ['stage']
STAGE_FA = {
    'waiting_exam': 'در انتظار معاینه', 'examined': 'معاینه شده', 'in_delivery': 'در حال تحویل',
    'waiting_qc': 'در انتظار کنترل کیفی', 'completed': 'تکمیل شده',
}
CLASS_FA = dict(Patient.CLASS_CHOICES)


def patient_created(p):
    reason = (p.visit_reason or '').strip()
    return dict(
        event_type='file_created', patient_id=p.pk, user_id=p.created_by_id,
        occurred_at=p.created_at, dedupe_key=f'file_created:{p.pk}',
        title=f'تشکیل پرونده {fa(p.case_number)}',
        description=f'علت مراجعه: {reason}' if reason else '',
    )


def patient_changes(p, old):
    """old: دیکشنری مقادیر قبلی (از pre_save). خروجی: لیستی از 0 تا 2 رویداد."""
    if not old:
        return []
    lines = []
    for f, label in PATIENT_FIELDS.items():
        o, n = _norm(old.get(f)), _norm(getattr(p, f, None))
        if o == n:
            continue
        if f == 'patient_class':
            lines.append(f'{label}: {CLASS_FA.get(o, o)} ← {CLASS_FA.get(n, n)}')
        elif f in PATIENT_SHOW_VALUES:
            lines.append(f'{label}: {fa(o) or "—"} ← {fa(n) or "—"}')
        else:
            lines.append(label)

    events = []
    if lines:
        events.append(dict(event_type='file_updated', patient_id=p.pk,
                           title='ویرایش اطلاعات پرونده', description='\n'.join(lines)))
    o_stage, n_stage = _norm(old.get('stage')), _norm(p.stage)
    if o_stage != n_stage:
        events.append(dict(
            event_type='patient_stage_changed', patient_id=p.pk,
            title=f'مرحله پرونده: {STAGE_FA.get(n_stage, n_stage)}',
            description=f'{STAGE_FA.get(o_stage, o_stage)} ← {STAGE_FA.get(n_stage, n_stage)}'))
    return events


def document_uploaded(doc):
    return dict(
        event_type='document_uploaded', patient_id=doc.patient_id, user_id=doc.uploaded_by_id,
        occurred_at=doc.uploaded_at or doc.created_at, dedupe_key=f'document:{doc.pk}',
        title='بارگذاری مدرک', description=(doc.description or '')[:200],
    )


# ───────────────────────── معاینه ─────────────────────────

def exam_created(e):
    desc = []
    if e.doctor_name:
        desc.append(f'پزشک: {e.doctor_name}')
    if e.chief_complaint:
        desc.append(f'شرح حال: {_short(e.chief_complaint)}')
    return dict(
        event_type='exam_created', patient_id=e.patient_id, occurred_at=e.exam_date,
        dedupe_key=f'exam_created:{e.pk}', title='ثبت معاینه',
        description='\n'.join(desc), data={'exam_id': e.pk},
    )


def exam_updated(e):
    return dict(event_type='exam_updated', patient_id=e.patient_id,
                title='ویرایش معاینه', data={'exam_id': e.pk})


# ───────────────────────── سفارش ─────────────────────────

def order_created(order, occurred_at=None):
    """نیاز به order.items (ترجیحاً با prefetch items__service)."""
    items = [i for i in order.items.all() if i.status != 'cancelled']
    names = '، '.join(i.service.name for i in items[:6])
    if len(items) > 6:
        names += '، …'
    desc = [f'{fa(len(items))} قلم' + (f': {names}' if names else '')]
    desc.append(f'مبلغ کل: {money(order.total_price)} تومان')
    return dict(
        event_type='order_created', patient_id=order.patient_id, order_id=order.pk,
        user_id=order.created_by_id, occurred_at=occurred_at or order.order_date,
        dedupe_key=f'order_created:{order.pk}', title=f'ثبت نهایی سفارش #{fa(order.pk)}',
        description='\n'.join(desc), data={'order_id': order.pk},
    )


_ORDER_STATUS_EVENTS = {
    'ready': ('order_ready', 'سفارش آماده تحویل شد', None),
    'delivered': ('order_delivered', 'سفارش به مراجع تحویل شد', 'order_delivered:{id}'),
    'cancelled': ('order_cancelled', 'سفارش لغو شد', 'order_cancelled:{id}'),
}


def order_status_event(order, status, occurred_at=None):
    spec = _ORDER_STATUS_EVENTS.get(status)
    if not spec:
        return None
    etype, title, key = spec
    user_id = {'ready': order.ready_by_id, 'delivered': order.delivered_by_id}.get(status)
    return dict(
        event_type=etype, patient_id=order.patient_id, order_id=order.pk, user_id=user_id,
        occurred_at=occurred_at, title=f'{title} (#{fa(order.pk)})',
        dedupe_key=key.format(id=order.pk) if key else None,
        data={'order_id': order.pk},
    )


# ───────────────────────── مالی ─────────────────────────

def payment_added(pay):
    desc = [f'سفارش #{fa(pay.order_id)} — {pay.get_method_display()}']
    if pay.reference_number:
        desc.append(f'شماره پیگیری: {fa(pay.reference_number)}')
    return dict(
        event_type='payment_added', patient_id=pay.order.patient_id, order_id=pay.order_id,
        user_id=pay.received_by_id, occurred_at=pay.paid_at, dedupe_key=f'payment:{pay.pk}',
        title=f'پرداخت {money(pay.amount)} تومان', description='\n'.join(desc),
        data={'payment_id': pay.pk, 'amount': str(pay.amount), 'method': pay.method},
    )


def payment_edited(pay, old_amount):
    return dict(
        event_type='payment_edited', patient_id=pay.order.patient_id, order_id=pay.order_id,
        user_id=pay.edited_by_id, title='ویرایش پرداخت',
        description=f'سفارش #{fa(pay.order_id)}\nمبلغ: {money(old_amount)} ← {money(pay.amount)} تومان',
        data={'payment_id': pay.pk},
    )


def payment_deleted(pay):
    return dict(
        event_type='payment_deleted', patient_id=pay.order.patient_id, order_id=pay.order_id,
        title='حذف پرداخت',
        description=f'سفارش #{fa(pay.order_id)}\nمبلغ حذف‌شده: {money(pay.amount)} تومان',
        data={'payment_id': pay.pk, 'amount': str(pay.amount)},
    )


def invoice_issued(inv):
    return dict(
        event_type='invoice_issued', patient_id=inv.order.patient_id, order_id=inv.order_id,
        user_id=inv.issued_by_id, occurred_at=inv.issued_at, dedupe_key=f'invoice:{inv.pk}',
        title=f'صدور فاکتور {fa(inv.invoice_number)}', description=f'سفارش #{fa(inv.order_id)}',
        data={'invoice_number': inv.invoice_number},
    )


# ───────────────────────── کارگاه ─────────────────────────

def workshop_log(log):
    """WorkshopStatusLog -> رویداد (یا None برای لاگ‌های داخلی که در پرونده نمی‌خواهیم)."""
    base = dict(patient_id=log.patient_id, order_id=log.order_id, user_id=log.created_by_id,
                occurred_at=log.created_at, dedupe_key=f'wslog:{log.pk}')
    a = log.action

    if a == 'status_change':
        svc = log.item.service.name if log.item_id else ''
        new = log.new_status_label or ''
        old = log.old_status_label or ''
        desc = f'{old} ← {new}' if old else new
        if log.new_status in ('needs_revision', 'cancelled') and log.description:
            desc += f'\nدلیل: {log.description}'
        return dict(base, event_type='item_status_changed',
                    title=f'{svc}: {new}' if svc else new, description=desc,
                    data={'item_id': log.item_id, 'old': log.old_status, 'new': log.new_status})
    if a == 'measurement_request':
        return dict(base, event_type='measurement_requested',
                    title='پرونده برای اندازه‌گیری به کارگاه ارسال شد')
    if a == 'measurement_complete':
        return dict(base, event_type='measurement_completed',
                    title='اندازه‌گیری تکمیل شد و پرونده به پذیرش برگشت')
    if a == 'measurement_return':
        return dict(base, event_type='measurement_returned',
                    title='کارگاه پرونده را بدون تکمیل برگرداند', description=log.description or '')
    return None


# ───────────────────────── نوبت ─────────────────────────

_APPT_TYPE = {str(k): str(v) for k, v in AppointmentType.choices}
APPT_FIELD_LABELS = {
    'patient': 'پرونده', 'first_name': 'نام', 'last_name': 'نام خانوادگی',
    'phone_number_1': 'شماره تماس اصلی', 'phone_number_2': 'شماره تماس دوم',
    'referrer': 'معرف', 'date': 'تاریخ', 'start_time': 'ساعت شروع', 'end_time': 'ساعت پایان',
    'appointment_type': 'نوع نوبت', 'status': 'وضعیت', 'status_note': 'توضیحات وضعیت',
    'extra_data': 'اطلاعات تکمیلی',
}
_SMS_FLAGS = {'address_sms_sent': 'پیامک آدرس', 'reminder_sms_sent': 'پیامک یادآوری'}


def _fa_date(v):
    return fa(str(v)[:10].replace('-', '/')) if v else '—'


def _fa_time(v):
    return fa(str(v)[:5]) if v else '—'


def _when(d, t):
    parts = []
    if d:
        parts.append(_fa_date(d))
    if t:
        parts.append('ساعت ' + _fa_time(t))
    return ' '.join(parts)


def _appt_patient_id(ch, appt):
    if appt is not None:
        return appt.patient_id
    raw = ch.get('patient')
    if isinstance(raw, dict):
        raw = raw.get('new') or raw.get('old')
    try:
        pid = int(raw)
    except (TypeError, ValueError):
        return None
    return pid if Patient.objects.filter(pk=pid).exists() else None


def _extra_flags_diff(val):
    old, new = val.get('old') or {}, val.get('new') or {}
    if not isinstance(old, dict) or not isinstance(new, dict):
        return [], True
    flags, other = [], False
    for k in set(old) | set(new):
        if old.get(k) == new.get(k):
            continue
        if k in _SMS_FLAGS:
            flags.append((_SMS_FLAGS[k], bool(new.get(k))))
        else:
            other = True
    return flags, other


def appointment_log(log):
    ch = log.changes or {}
    appt = log.appointment
    action = log.action
    base = dict(
        patient_id=_appt_patient_id(ch, appt), appointment_id=log.appointment_id,
        user_id=log.changed_by_id, occurred_at=log.created_at, dedupe_key=f'applog:{log.pk}',
        data={'appointment_id': log.appointment_id or log.appointment_snapshot_id, 'action': action},
    )

    if action in ('create', 'delete'):
        type_label = _APPT_TYPE.get(str(ch.get('appointment_type')), '')
        when = _when(ch.get('date'), ch.get('start_time'))
        lines = [f'زمان نوبت: {when}'] if when else []
        if not base['patient_id']:
            name = f"{ch.get('first_name') or ''} {ch.get('last_name') or ''}".strip()
            if name:
                lines.append(f'مراجع: {name}')
        if action == 'create':
            return dict(base, event_type='appointment_created',
                        title=f'ثبت نوبت {type_label}'.strip(), description='\n'.join(lines))
        return dict(base, event_type='appointment_deleted', title='حذف نوبت',
                    description='\n'.join(lines))

    when_now = _when(appt.date, appt.start_time) if appt else ''

    if action == 'status_change':
        st = ch.get('status')
        note_val = ch.get('status_note')
        note = note_val.get('new') if isinstance(note_val, dict) else ''
        if isinstance(st, dict):
            new = st.get('new_label') or st.get('new')
            old = st.get('old_label') or st.get('old')
            lines = [f'{old} ← {new}']
            if note:
                lines.append(f'توضیحات: {note}')
            if when_now:
                lines.append(f'زمان نوبت: {when_now}')
            return dict(base, event_type='appointment_status_changed',
                        title=f'وضعیت نوبت: {new}', description='\n'.join(lines))
        return dict(base, event_type='appointment_status_changed',
                    title='ویرایش توضیحات وضعیت نوبت', description=note or '')

    # update
    parts, sms_only = [], True
    for key, val in ch.items():
        if not isinstance(val, dict):
            continue
        label = APPT_FIELD_LABELS.get(key, key)
        if key == 'extra_data':
            flags, other = _extra_flags_diff(val)
            for name, state in flags:
                parts.append(f'{name}: ' + ('ارسال شد' if state else 'علامت ارسال برداشته شد'))
                if not state:
                    sms_only = False
            if other or not flags:
                parts.append(label)
                sms_only = False
            continue
        sms_only = False
        if key == 'date':
            parts.append(f"{label}: {_fa_date(val.get('old'))} ← {_fa_date(val.get('new'))}")
        elif key in ('start_time', 'end_time'):
            parts.append(f"{label}: {_fa_time(val.get('old'))} ← {_fa_time(val.get('new'))}")
        elif key == 'appointment_type':
            parts.append(f"{label}: {val.get('old_label') or val.get('old')} ← {val.get('new_label') or val.get('new')}")
        else:
            parts.append(label)

    if sms_only and set(ch) == {'extra_data'} and parts:
        return dict(base, event_type='sms_out', title='پیامک نوبت (علامت‌گذاری دستی)',
                    description='\n'.join(parts))
    if when_now:
        parts.append(f'زمان نوبت: {when_now}')
    return dict(base, event_type='appointment_updated', title='ویرایش نوبت',
                description='\n'.join(parts))


# ───────────────────────── تماس و پیامک گوشی ─────────────────────────
from django.db.models import Q  # noqa: E402

from apps.appointments.models import Appointment  # noqa: E402

from .phones import match_phone, normalize_phone  # noqa: E402

_CALL_TYPES = {'incoming': 'call_in', 'outgoing': 'call_out',
               'missed': 'call_missed', 'rejected': 'call_missed'}


def _orphan_appointment_id(ph):
    tail = ph[-10:]
    cond = Q()
    for t in {tail, tail.translate(_FA)}:
        cond |= Q(phone_number_1__contains=t) | Q(phone_number_2__contains=t)
    qs = Appointment.objects.filter(patient__isnull=True).filter(cond).order_by('-id')[:5]
    for a in qs:
        if ph in {normalize_phone(a.phone_number_1), normalize_phone(a.phone_number_2)}:
            return a.pk
    return None


def _phone_target(number, cache=None):
    """
    unique    -> رویداد به همان پرونده وصل می‌شود
    ambiguous -> بدون پرونده + needs_review (کودک/والدین؛ هرگز خودکار وصل نمی‌شود)
    none      -> اگر نوبتِ بدون پرونده‌ای با این شماره هست به همان نوبت، وگرنه None (ثبت نمی‌شود)
    """
    ph = normalize_phone(number)
    if len(ph) < 7:
        return None
    if cache is not None and ph in cache:
        return cache[ph]
    m = match_phone(ph)
    if m.status == 'unique':
        target = dict(patient_id=m.patients[0].pk, appointment_id=None, needs_review=False, candidates=[])
    elif m.status == 'ambiguous':
        target = dict(patient_id=None, appointment_id=None, needs_review=True,
                      candidates=[p.pk for p in m.patients])
    else:
        appt_id = _orphan_appointment_id(ph)
        target = (dict(patient_id=None, appointment_id=appt_id, needs_review=False, candidates=[])
                  if appt_id else None)
    if cache is not None:
        cache[ph] = target
    return target


def _phone_event(base, target, number, name):
    data = {'phone': normalize_phone(number), 'contact_name': name or ''}
    if target['needs_review']:
        data.update(ambiguous=True, candidates=target['candidates'])
    return dict(
        base, source='phone_sync', contact_phone=number,
        patient_id=target['patient_id'], appointment_id=target['appointment_id'],
        needs_review=target['needs_review'], data=data,
    )


def call_log(log, cache=None):
    etype = _CALL_TYPES.get(log.call_type)
    if not etype:
        return None
    if etype == 'call_out' and not log.duration:
        etype = 'call_no_answer'
    target = _phone_target(log.number, cache)
    if target is None:
        return None
    lines = []
    if log.name:
        lines.append(f'مخاطب: {log.name}')
    if log.duration:
        m, s = divmod(int(log.duration), 60)
        lines.append(f'مدت: {fa(m)} دقیقه {fa(s)} ثانیه')
    base = dict(event_type=etype, occurred_at=log.date, dedupe_key=f'calllog:{log.pk}',
                description='\n'.join(lines))
    return _phone_event(base, target, log.number, log.name)


def sms_log(log, cache=None):
    etype = {'inbox': 'sms_in', 'sent': 'sms_out'}.get(log.sms_type)
    if not etype:
        return None
    target = _phone_target(log.number, cache)
    if target is None:
        return None
    body = (log.body or '').strip()
    if etype == 'sms_out' and target['patient_id'] and body:
        # پیامکی که از خود سیستم فرستاده شده قبلاً در SendSMSView ثبت شده؛ دوباره ثبتش نکن
        from .models import PatientEvent
        if PatientEvent.objects.filter(
                patient_id=target['patient_id'], event_type='sms_out', source='system',
                occurred_at__range=(log.date - timedelta(minutes=15), log.date + timedelta(minutes=15)),
                description__contains=body[:40]).exists():
            return None
    lines = ([f'مخاطب: {log.name}'] if log.name else []) + ([_short(body)] if body else [])
    base = dict(event_type=etype, occurred_at=log.date, dedupe_key=f'smslog:{log.pk}',
                description='\n'.join(lines))
    return _phone_event(base, target, log.number, log.name)

def visit_fee_event(fee):
    label = 'معاف شد' if fee.status == 'waived' else f'{money(fee.amount)} تومان دریافت شد'
    return dict(
        event_type='visit_fee_paid', patient_id=fee.patient_id, user_id=fee.received_by_id,
        occurred_at=fee.paid_at, dedupe_key=f'visitfee:{fee.pk}:{fee.status}',
        title=f'حق ویزیت {label}', description=fee.get_reason_display(),
    )