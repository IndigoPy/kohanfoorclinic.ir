from django.conf import settings

from ..models import Appointment

FREE_STATUSES = ('canceled', 'no_show', 'rescheduled')


def _minutes(t):
    return t.hour * 60 + t.minute


def _span(start, end):
    s = _minutes(start)
    e = _minutes(end) if end else s + settings.APPOINTMENT_DURATION_MINUTES
    return s, e


def conflict_message(date, start, end=None, exclude_pk=None):
    """اگر ظرفیت پر باشد متن خطا، وگرنه None"""
    new_start, new_end = _span(start, end)
    if new_end <= new_start:
        return 'ساعت پایان باید بعد از ساعت شروع باشد.'

    others = (Appointment.objects.filter(date=date)
              .exclude(status__in=FREE_STATUSES)
              .exclude(appointment_type='clinic_call')   # تماس تلفنی جا اشغال نمی‌کند
              .exclude(pk=exclude_pk))
    spans = [_span(a.start_time, a.end_time) for a in others]
    spans = [(s, e) for s, e in spans if s < new_end and e > new_start]

    # بیشترین تعداد نوبت هم‌زمان در بازه‌ی جدید
    points = [new_start] + [s for s, _ in spans if s > new_start]
    busiest = max(sum(s <= p < e for s, e in spans) for p in points)

    if busiest >= settings.APPOINTMENT_CAPACITY:
        return 'ظرفیت این ساعت تکمیل است. زمان دیگری انتخاب کنید.'
    return None