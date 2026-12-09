from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from apps.core.decorators import group_required
from apps.reception.utils import parse_jalali_date, to_persian_date_str
from apps.workshop.selectors.reports import build_report


@login_required
@group_required('Workshop', 'Examiner')
def workshop_report(request):
    today = timezone.localdate()
    date_to = today
    date_from = today - timedelta(days=30)

    raw_from = request.GET.get('from', '').strip()
    raw_to = request.GET.get('to', '').strip()
    if raw_from or raw_to:
        parsed_from = parse_jalali_date(raw_from) if raw_from else date_from
        parsed_to = parse_jalali_date(raw_to) if raw_to else date_to
        if parsed_from is None or parsed_to is None:
            messages.error(request, 'فرمت تاریخ معتبر نیست (مثال: 1405/04/30).')
        elif parsed_from > parsed_to:
            messages.error(request, 'تاریخ شروع نمی‌تواند بعد از تاریخ پایان باشد.')
        else:
            date_from, date_to = parsed_from, parsed_to

    context = build_report(date_from, date_to)
    context.update({
        'from_jalali': to_persian_date_str(date_from),
        'to_jalali': to_persian_date_str(date_to),
    })
    return render(request, 'workshop/report.html', context)