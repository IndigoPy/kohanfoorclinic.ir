from collections import Counter
from datetime import time

import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.decorators import group_required, user_in_groups
from apps.reception.utils import to_persian_date_str
from .hours import balance, locked
from .models import Assignment, Attendance, DailyReport, Shift, StaffRequest
from .roles import staff_users
from .views import ALL, EVALUATORS, OWNERS, _number


@login_required
@group_required(*ALL)
@transaction.atomic
def attendance(request):
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    user = request.user
    staff = User.objects.filter(Q(pk__in=staff_users()) | Q(attendance__isnull=False),
                                is_active=True).distinct().order_by('username')
    if manager and request.GET.get('user'):
        user = get_object_or_404(staff, pk=_number(request.GET['user']))
    if request.method == 'POST':
        User.objects.select_for_update().get(pk=user.pk)
    now = timezone.localtime()
    today = now.date()
    rows = Attendance.objects.filter(user=user)
    current = rows.filter(end=None).first()
    own = user == request.user
    if request.method == 'POST':
        action = request.POST.get('action')
        if own and action == 'in':
            if current or locked(user, today):
                messages.error(request, 'ورود باز دارید یا ماه بسته است.')
            else:
                Attendance.objects.create(user=user, date=today, start=now.time())
                messages.success(request, 'ورود ثبت شد.')
        elif action in ('out', 'close'):
            if not current or current.pk != _number(request.POST.get('id', '')):
                messages.error(request, 'این ورود قبلاً بسته شده است.')
                return redirect(request.get_full_path())
            if locked(user, current.date):
                messages.error(request, 'ماه بسته است.')
                return redirect(request.get_full_path())
            if action == 'out' and own and current.date == today:
                end = now.time()
            elif action == 'close' and manager and not own:
                current.reason = request.POST.get('reason', '').strip()[:400]
                try:
                    end = time.fromisoformat(request.POST.get('end', ''))
                    if end.tzinfo or not current.reason or (current.date == today and end > now.time()):
                        raise ValueError
                except ValueError:
                    messages.error(request, 'ساعت خروج واقعی و علت اصلاح را وارد کنید.')
                    return redirect(request.get_full_path())
            else:
                raise PermissionDenied
            if end <= current.start:
                messages.error(request, 'خروج باید پس از ورود و در همان روز باشد.')
            else:
                current.end, current.closed_by, current.closed_at = end, request.user, now
                current.save()
                messages.success(request, 'خروج ثبت شد.')
        else:
            raise PermissionDenied
        return redirect(request.get_full_path())
    page = Paginator(rows.select_related('closed_by'), 31).get_page(request.GET.get('page'))
    for entry in page:
        entry.jdate = to_persian_date_str(entry.date)
    return render(request, 'personnel/attendance.html', dict(person=user, own=own, staff=staff,
        manager=manager, current=current, page=page, today=today, date=to_persian_date_str(today),
        current_date=to_persian_date_str(current.date) if current else '',
        shift=Shift.objects.filter(user=user, date=today).first()))


def overview(staff, reports):
    now = timezone.localtime()
    today = now.date()
    month = jdatetime.date.fromgregorian(date=today)
    shifts = {s.user_id: s for s in Shift.objects.filter(date=today)}
    entries = {p.user_id: p for p in Attendance.objects.filter(end=None)}
    seen = set(Attendance.objects.filter(date=today).values_list('user_id', flat=True))
    leave = {r.user_id for r in StaffRequest.objects.filter(date=today, status='approved',
             kind__in=['hourly', 'leave']) if r.kind == 'leave' or r.start <= now.time() < r.end}
    overdue = Counter(Assignment.objects.filter(status__in=['open', 'doing'], due__lt=today)
                      .values_list('user_id', flat=True))
    pending = Counter(StaffRequest.objects.filter(status='pending').values_list('user_id', flat=True))
    submitted = Counter(r.user_id for r in reports if r.status == DailyReport.SUBMITTED)
    rows = []
    counts = Counter()
    for person in staff:
        uid = person.pk
        shift = shifts.get(uid)
        entry = entries.get(uid)
        if entry and entry.date < today:
            state = 'خروج ثبت نشده'
        elif uid in leave:
            state = 'مرخصی'
        elif entry:
            state = 'حاضر'
        elif uid in seen:
            state = 'خارج شده'
        elif shift and shift.start and now.time() >= shift.start:
            state = 'بدون ورود'
        elif shift and shift.start:
            state = 'پیش از شیفت'
        else:
            state = 'تعطیل' if shift else 'بدون برنامه'
        counts[state] += 1
        rows.append(dict(person=person, state=state, shift=shift, entry=entry,
                         hours=balance(person, month.year, month.month), late=overdue[uid],
                         pending=pending[uid], reports=submitted[uid]))
    cards = [('حاضر', counts['حاضر']), ('در مرخصی', counts['مرخصی']),
             ('بدون ورود', counts['بدون ورود']), ('خروج ثبت نشده', counts['خروج ثبت نشده']),
             ('درخواست باز', sum(pending.values())), ('وظیفه عقب‌افتاده', sum(overdue.values()))]
    return dict(rows=rows, cards=cards, date=to_persian_date_str(today))
