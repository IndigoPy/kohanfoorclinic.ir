from django import template
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html

from apps.crm.followups import assignable_users
from apps.crm.models import FOLLOWUP_REASONS, FollowUp, PatientEvent
from apps.crm import tags as tag_service  # noqa: E402

register = template.Library()
_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


@register.inclusion_tag('crm/partials/finance_events.html')
def finance_events(patient, limit=100):
    """رویدادهای مالی پرونده (پرداخت، ویرایش/حذف پرداخت، فاکتور) برای تب مالی."""
    events = (PatientEvent.objects
              .filter(patient=patient, category='finance')
              .select_related('created_by')[:limit])
    return {'events': events}


@register.inclusion_tag('crm/partials/_followup_modals.html', takes_context=True)
def followup_modals(context, patient=None):
    """مودال‌های ایجاد/انجام پیگیری. با patient: مراجع ثابت؛ بدون آن: جستجوی مراجع."""
    request = context.get('request')
    return {
        'patient': patient,
        'users': assignable_users(),
        'reasons': list(FOLLOWUP_REASONS.items()),
        'current_user': getattr(request, 'user', None),
        'csrf_token': context.get('csrf_token'),
    }


@register.simple_tag
def followup_badge(user):
    """تعداد پیگیری‌های سررسیدشده/عقب‌افتاده‌ی من یا بدون مسئول، برای منوی کناری."""
    if not getattr(user, 'is_authenticated', False):
        return ''
    n = (FollowUp.objects
         .filter(status=FollowUp.STATUS_OPEN, due_date__lte=timezone.localdate())
         .filter(Q(assigned_to=user) | Q(assigned_to__isnull=True)).count())
    if not n:
        return ''
    return format_html(
        '<span class="badge bg-danger rounded-pill" style="margin-inline-start:auto">{}</span>',
        str(n).translate(_FA))

@register.inclusion_tag('crm/partials/patient_tags.html')
def patient_tags(patient):
    """چیپ‌های برچسب + افزودن/حذف، برای هدر پرونده."""
    return tag_service.tag_context(patient)