# apps/crm/messaging.py
"""جایگذاری متغیرهای قالب پیامک. متغیر ناشناخته دست‌نخورده می‌ماند و خطا نمی‌دهد."""
import re

from django.conf import settings

from apps.core.templatetags.persian_date import jalali_long, persian_digits

VARIABLES = {
    'name': 'نام مراجع',
    'date': 'تاریخ نوبت',
    'time': 'ساعت نوبت',
    'clinic': 'نام کلینیک',
    'type': 'نوع نوبت',
    'link': 'لینک نظرسنجی (فقط قالب نظرسنجی)',
}
_VAR = re.compile(r'\{(\w+)\}')


def used_variables(body):
    return set(_VAR.findall(body or ''))


def clinic_name():
    return getattr(settings, 'CRM_CLINIC_NAME', 'کلینیک کهن')


def appointment_context(appt):
    return {
        'name': appt.display_name or 'مراجع گرامی',
        'date': jalali_long(appt.date) if appt.date else '',
        'time': persian_digits(appt.start_time.strftime('%H:%M')) if appt.start_time else '',
        'clinic': clinic_name(),
        'type': appt.get_appointment_type_display(),
    }


def render_text(body, ctx):
    return _VAR.sub(lambda m: str(ctx.get(m.group(1), m.group(0))), body or '')


def render_for_appointment(body, appt):
    return render_text(body, appointment_context(appt))
