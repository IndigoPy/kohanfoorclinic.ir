from django.contrib import messages

from apps.reception.utils import parse_jalali_date

from .. import funnel

MAX_SPAN_DAYS = 800


def resolve_range(request, default_days=90):
    d_from, d_to = funnel.default_range(default_days)
    raw_from = request.GET.get('from', '').strip()
    raw_to = request.GET.get('to', '').strip()
    days = request.GET.get('days', '').strip()

    if days.isdigit() and 0 < int(days) <= 730:
        return funnel.default_range(int(days))
    if raw_from or raw_to:
        pf = parse_jalali_date(raw_from) if raw_from else d_from
        pt = parse_jalali_date(raw_to) if raw_to else d_to
        if pf is None or pt is None:
            messages.error(request, 'فرمت تاریخ معتبر نیست (مثال: 1405/04/30).')
        elif pf > pt:
            messages.error(request, 'تاریخ شروع نمی‌تواند بعد از تاریخ پایان باشد.')
        elif (pt - pf).days > MAX_SPAN_DAYS:
            messages.error(request, 'بازه‌ی گزارش حداکثر ۸۰۰ روز می‌تواند باشد.')
        else:
            d_from, d_to = pf, pt
    return d_from, d_to