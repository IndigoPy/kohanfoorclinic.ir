from datetime import time, timedelta

import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.decorators import group_required, user_in_groups
from apps.core.notifications import notify_users, notify_groups
from apps.reception.utils import parse_jalali_date, to_persian_date_str
from .hours import WEEK, balance, bounds, locked as month_locked
from .models import Assignment, Shift, StaffRequest
from .roles import staff_users
from .routines import sync
from .views import ALL, EVALUATORS, OWNERS, _number, _request_notice


def active_staff():
    return staff_users().filter(is_active=True).order_by('first_name', 'username')


@login_required
@group_required(*ALL)
@transaction.atomic
def tasks(request):
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    today = timezone.localdate()
    staff = active_staff()
    url = reverse('personnel:tasks')
    if request.method == 'POST':
        post = request.POST
        action = post.get('action')
        if action == 'assign' and manager:
            user = get_object_or_404(staff, pk=_number(post.get('user', '')))
            due = parse_jalali_date(post.get('due', ''))
            title = post.get('title', '').strip()
            if not title or not due or due < today or user == request.user:
                messages.error(request, 'عنوان، همکار دیگر و مهلت معتبر از امروز به بعد را انتخاب کنید.')
                return redirect(url)
            task = Assignment.objects.create(user=user, manager=request.user, title=title[:180],
                due=due, urgent=bool(post.get('urgent')), instructions=post.get('instructions', '').strip()[:2000])
            recipient = user
        else:
            task = get_object_or_404(Assignment.objects.select_for_update(), pk=_number(post.get('id', '')))
            own = task.user_id == request.user.pk
            recipient = task.manager if own else task.user
            if own and task.status in ('open', 'doing') and action == 'submit':
                task.result = post.get('result', '').strip()[:2000]
                if not task.result:
                    messages.error(request, 'نتیجه کار را وارد کنید.')
                    return redirect(url)
                task.status, task.submitted = 'review', today
            elif own and task.status == 'open' and action == 'start':
                task.status = 'doing'
            elif manager and not own and task.status == 'review' and action in ('accept', 'return'):
                task.feedback = post.get('feedback', '').strip()[:1000]
                if action == 'return' and not task.feedback:
                    messages.error(request, 'دلیل بازگشت را بنویسید.')
                    return redirect(url)
                task.status = 'done' if action == 'accept' else 'doing'
            elif manager and not own and task.status in ('open', 'doing') and action == 'cancel':
                task.status = 'cancelled'
            else:
                raise PermissionDenied
            task.save()
        if recipient:
            _request_notice(notify_users, [recipient], title=task.get_status_display(), message=task.title, url=url)
        elif task.status == 'review':
            _request_notice(notify_groups, EVALUATORS + OWNERS, title='نتیجه وظیفه روزانه', message=task.title, url=url)
        messages.success(request, 'وضعیت وظیفه ثبت شد.')
        return redirect(url)
    sync()
    rows = Assignment.objects.select_related('user', 'manager')
    if not manager:
        rows = rows.filter(user=request.user)
    state = request.GET.get('state', 'active')
    if state in dict(Assignment.STATES):
        rows = rows.filter(status=state)
    else:
        state = 'active'
        rows = rows.exclude(status__in=['done', 'cancelled'])
    rows = rows.order_by('-urgent', 'due', '-pk')
    page = Paginator(rows, 30).get_page(request.GET.get('page'))
    for task in page:
        task.late = task.due < today and task.status in ('open', 'doing')
        task.deadline = to_persian_date_str(task.due)
    return render(request, 'personnel/tasks.html', dict(manager=manager, staff=staff.exclude(pk=request.user.pk),
        today=to_persian_date_str(today), page=page, states=Assignment.STATES, state=state))


@login_required
@group_required(*ALL)
@transaction.atomic
def calendar(request):
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    staff = active_staff()
    user = request.user
    if manager:
        uid = _number(request.GET.get('user', ''))
        user = get_object_or_404(staff, pk=uid) if uid else staff.first()
        if not user:
            messages.info(request, 'هنوز پرسنل فعالی تعریف نشده است.')
            return redirect('personnel:list')
    now = jdatetime.date.fromgregorian(date=timezone.localdate())
    year = _number(request.GET.get('year', '')) or now.year
    month = _number(request.GET.get('month', '')) or now.month
    if not (1300 <= year <= 1500 and 1 <= month <= 12):
        return redirect('personnel:calendar')
    start, stop = bounds(year, month)
    if request.method == 'POST' and manager:
        User.objects.select_for_update().get(pk=user.pk)
    locked = month_locked(user, start)
    if request.method == 'POST':
        if not manager or locked:
            raise PermissionDenied
        post = request.POST
        first = parse_jalali_date(post.get('first', ''))
        last = parse_jalali_date(post.get('last', ''))
        weekdays = post.getlist('weekday')
        try:
            if not first or not last or not start <= first <= last < stop or not weekdays:
                raise ValueError
            begin = end = None
            if post.get('mode') == 'work':
                begin, end = [time.fromisoformat(post.get(k, '')) for k in ('start', 'end')]
                if begin.tzinfo or end.tzinfo or begin >= end or begin.second or end.second:
                    raise ValueError
            elif post.get('mode') != 'off':
                raise ValueError
        except ValueError:
            messages.error(request, 'بازه را در همین ماه، روزهای هفته و زمان شروع و پایان معتبر انتخاب کنید.')
            return redirect(request.get_full_path())
        leaves = StaffRequest.objects.filter(user=user, kind='hourly', status__in=('approved', 'pending'),
                                             date__range=(first, last))
        for leave in leaves:
            if str((leave.date.weekday()+2) % 7) in weekdays and (
                    not begin or begin > leave.start or end < leave.end):
                messages.error(request, 'این برنامه با مرخصی ساعتی ثبت‌شده تداخل دارد.')
                return redirect(request.get_full_path())
        count = 0
        for offset in range((last-first).days + 1):
            day = first + timedelta(days=offset)
            if str((day.weekday()+2) % 7) in weekdays:
                Shift.objects.update_or_create(user=user, date=day,
                    defaults=dict(start=begin, end=end, planner=request.user))
                count += 1
        if count:
            _request_notice(notify_users, [user], title='تغییر برنامه شیفت', message=f'{year}/{month}',
                            url=reverse('personnel:calendar')+f'?year={year}&month={month}&user={user.pk}')
            messages.success(request, f'برنامه {count} روز ثبت شد.')
        else:
            messages.warning(request, 'هیچ روزی با این انتخاب مطابقت نداشت.')
        return redirect(request.get_full_path())
    return render(request, 'personnel/calendar.html', dict(manager=manager, staff=staff, person=user,
        year=year, month=month, months=range(1,13), weekdays=WEEK, locked=locked,
        first=to_persian_date_str(start), last=to_persian_date_str(stop-timedelta(days=1)),
        hours=balance(user, year, month)))

