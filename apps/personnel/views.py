import csv
from functools import partial
from datetime import time, timedelta
from decimal import Decimal, InvalidOperation

import jdatetime
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.core.paginator import Paginator
from django.urls import reverse
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required, user_in_groups
from apps.core.notifications import notify_groups, notify_users
from apps.reception.utils import normalize_digits, parse_jalali_date, to_persian_date_str

from . import autofill, hours
from .models import DailyReport, MonthlyApproval, StaffRequest, Assignment, Shift
from .rubric import MONEY_KEYS
from .roles import ROLES, RUBRICS, FORMS, DEDUCTIONS, role_for, staff_users
from .scoring import compute, level

STAFF = tuple(ROLES)
EVALUATORS = ('Manager',)
OWNERS = ('Owner',)
ALL = STAFF + EVALUATORS + OWNERS


def _number(raw):
    """عدد نامنفی یا None؛ ارقام فارسی و جداکننده هزارگان پذیرفته می‌شود."""
    raw = normalize_digits(raw).replace(',', '').replace('٬', '').replace('٫', '.').strip()
    try:
        n = Decimal(raw)
    except InvalidOperation:
        return None
    return int(n) if n.is_finite() and 0 <= n < 10**16 and n == n.to_integral_value() else None


def _defaults(day):
    """ساعت و سهمیه کتابچه بر اساس روز هفته. weekday: پنجشنبه=3، جمعه=4"""
    wd = day.weekday()
    if wd == 4:
        return dict(fu_target=0, revive_target=0)
    if wd == 3:
        return dict(start_time=time(10), end_time=time(15, 30), fu_target=5, revive_target=5)
    return dict(start_time=time(11), end_time=time(18), fu_target=6, revive_target=6)


def _log(report, user, action, **extra):
    report.history = report.history + [dict(
        at=timezone.now().isoformat(), by=user.get_username(), action=action, **extra)]


def _locked_month(report):
    return hours.locked(report.user, report.date)


@login_required
@group_required(*ALL)
def report_list(request):
    qs = DailyReport.objects.select_related('user')
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    if not manager:
        qs = qs.filter(user=request.user)
    rows = list(qs[:60])
    for r in rows:
        r.jdate = to_persian_date_str(r.date)
    return render(request, 'personnel/report_list.html', {
        'reports': rows, 'manager': manager, 'is_staff_member': user_in_groups(request.user, *STAFF)})


@login_required
@group_required(*STAFF)
def report_edit(request):
    today = timezone.localdate()
    raw = request.GET.get('date', '')
    day = parse_jalali_date(raw) if raw else today
    if day is None or day > today:
        messages.error(request, 'تاریخ معتبر نیست.')
        return redirect('personnel:list')

    report = DailyReport.objects.filter(user=request.user, date=day).first()
    if report and report.status != DailyReport.DRAFT:
        return redirect('personnel:detail', pk=report.pk)
    if report is None:
        role = role_for(request.user)
        defaults = _defaults(day) if role == 'Reception' else {}
        shift = Shift.objects.filter(user=request.user, date=day).first()
        if shift:
            defaults.update(start_time=shift.start, end_time=shift.end)
        report = DailyReport(user=request.user, date=day, role=role, **defaults)
    if _locked_month(report):
        messages.error(request, 'ماه تأیید شده است.')
        return redirect('personnel:list')
    fresh = autofill.collect(day, request.user, report.role)
    for key, value in fresh.items():
        if request.method == 'GET' and report.data.get(key) == report.system_data.get(key):
            report.data[key] = value
    report.system_data = {**report.system_data, **fresh}

    if request.method == 'POST':
        # آمار لحظه‌ای روز اصلی هنگام ویرایش روزهای بعد پاک نشود

        data = {}
        for _, fields in FORMS[report.role]:
            for key, _label, kind in fields:
                value = request.POST.get(key, '').strip()
                if kind == 'bool':
                    data[key] = bool(value)
                elif kind == 'text':
                    data[key] = value[:1000]
                else:
                    data[key] = _number(value)
        report.data = data
        day_type = request.POST.get('day_type')
        report.day_type = day_type if day_type in dict(DailyReport.DAY_TYPES) else 'normal'
        for name in ('start_time', 'end_time'):
            try:
                setattr(report, name, time.fromisoformat(normalize_digits(request.POST.get(name, ''))))
            except ValueError:
                setattr(report, name, None)
        if (bool(report.start_time) != bool(report.end_time) or
                (report.start_time and (report.start_time.tzinfo or report.end_time.tzinfo
                                       or report.end_time <= report.start_time))):
            messages.error(request, 'شروع و پایان را به ترتیب و در یک روز وارد کنید.')
            return redirect(request.get_full_path())
        data['_tasks'] = list(Assignment.objects.filter(user=request.user, submitted=day,
            status__in=('review', 'done')).values('id', 'title', 'result'))
        submit = request.POST.get('action') == 'submit'
        if submit:
            report.status = DailyReport.SUBMITTED
            report.submitted_at = timezone.now()
        _log(report, request.user, 'submit' if submit else 'save')
        report.save()
        messages.success(request, 'گزارش برای بررسی ارسال شد.' if submit else 'پیش‌نویس ذخیره شد.')
        if submit:
            flags = any(data.get(k) for k in data if k.startswith('is_'))
            notify_groups(EVALUATORS, title='گزارش روزانه جدید' + (' (نیازمند رسیدگی)' if flags else ''),
                          message=f'{request.user.get_full_name() or request.user.username}: {to_persian_date_str(day)}',
                          url=f'/personnel/report/{report.pk}/', level='warning' if flags else 'info')
            return redirect('personnel:detail', pk=report.pk)
        return redirect(request.get_full_path())

    sections = [(title, [(k, lbl, kind, report.data.get(k), report.system_data.get(k))
                         for k, lbl, kind in fields]) for title, fields in FORMS[report.role]]
    return render(request, 'personnel/report_form.html', {
        'role_label': ROLES[report.role], 'report': report, 'sections': sections, 'jdate': to_persian_date_str(day),
        'tasks': Assignment.objects.filter(user=request.user, submitted=day, status__in=('review', 'done')),
        'day_types': DailyReport.DAY_TYPES})


@login_required
@group_required(*ALL)
def report_detail(request, pk):
    report = get_object_or_404(DailyReport.objects.select_related('user', 'reviewed_by'), pk=pk)
    owner_of_report = report.user_id == request.user.id
    if not owner_of_report and not user_in_groups(request.user, *EVALUATORS, *OWNERS):
        raise PermissionDenied
    can_review = (user_in_groups(request.user, *EVALUATORS) and report.status != DailyReport.DRAFT
                  and (not owner_of_report or request.user.is_superuser) and not _locked_month(report))

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'object' and owner_of_report and report.status != DailyReport.DRAFT \
                and not _locked_month(report):
            report.objection = request.POST.get('objection', '').strip()[:2000]
            _log(report, request.user, 'objection', text=report.objection)
        elif can_review and action == 'reopen':
            reason = request.POST.get('reopen_reason', '').strip()
            if not reason:
                messages.error(request, 'دلیل بازگرداندن را بنویسید.')
                return redirect('personnel:detail', pk=pk)
            report.status, report.final_score, report.coverage = DailyReport.DRAFT, None, None
            _log(report, request.user, 'reopen', reason=reason, data=report.data)
        elif can_review and action in ('save_review', 'approve'):
            _apply_review(report, request)
            if action == 'approve':
                result = compute(report.scores, report.penalties, report.role)
                if result['missing']:
                    report.status, report.final_score, report.coverage = DailyReport.SUBMITTED, None, None
                    report.save()
                    messages.error(request, 'تکمیل نشده: ' + '، '.join(result['missing'][:6]))
                    return redirect('personnel:detail', pk=pk)
                report.coverage, report.final_score = result['coverage'], result['final']
                report.status = DailyReport.APPROVED if result['final'] is not None \
                    else DailyReport.INSUFFICIENT
                report.reviewed_by, report.reviewed_at = request.user, timezone.now()
            elif report.status != DailyReport.SUBMITTED:
                # تغییر امتیاز بعد از تأیید، تأیید دوباره لازم دارد
                report.status, report.final_score = DailyReport.SUBMITTED, None
            _log(report, request.user, action, scores=report.scores, penalties=report.penalties,
                 final=str(report.final_score))
        else:
            raise PermissionDenied
        report.save()
        url = f'/personnel/report/{report.pk}/'
        if action in ('approve', 'reopen'):
            notify_users([report.user], url=url, message=to_persian_date_str(report.date),
                         title='گزارش شما ارزیابی شد' if action == 'approve' else 'گزارش برای اصلاح برگشت')
        elif action == 'object':
            notify_groups(EVALUATORS, title='اعتراض به ارزیابی', message=to_persian_date_str(report.date), url=url)
        messages.success(request, 'ثبت شد.')
        return redirect('personnel:detail', pk=pk)

    d = report.data
    values = []
    for title, fields in FORMS[report.role]:
        rows = []
        for k, lbl, kind in fields:
            v = d.get(k)
            sys = report.system_data.get(k)
            if (v not in (None, '') and (kind != 'bool' or v)) or sys is not None:
                rows.append((lbl, v, kind, sys if sys is not None and sys != v else None))
        if rows:
            values.append((title, rows))

    # پیشنهاد خودکار برای آیتم‌های سهمیه‌ای
    suggest = {'fu1': (d.get('fu_calls'), report.fu_target),
               'rv2': (d.get('revive_calls'), report.revive_target)}
    suggest.update(report.system_data.get('_suggest', {}))
    rubric = []
    for title, items in RUBRICS[report.role]:
        rows = []
        for code, label, mx, kind in items:
            s = report.scores.get(code)
            if s is None:
                done, target = suggest.get(code, (None, None))
                s = {'done': done, 'target': target}
            rows.append((code, label, mx, kind, s))
        rubric.append((title, rows))

    return render(request, 'personnel/report_detail.html', {
        'role_label': ROLES[report.role], 'report': report, 'jdate': to_persian_date_str(report.date), 'values': values, 'tasks': report.data.get('_tasks', []),
        'money_total': sum(d.get(k) or 0 for k in MONEY_KEYS), 'rubric': rubric,
        'penalty_types': DEDUCTIONS[report.role], 'can_review': can_review,
        'can_object': owner_of_report and report.status != DailyReport.DRAFT,
        'result': compute(report.scores, report.penalties, report.role) if report.scores else None})


def _apply_review(report, request):
    post = request.POST
    scores = {}
    for _, items in RUBRICS[report.role]:
        for code, _label, _mx, kind in items:
            s = {'na': bool(post.get(f'na_{code}')), 'note': post.get(f'note_{code}', '').strip()[:300]}
            if kind == 'check':
                s['v'] = post.get(f'v_{code}', '')
            else:
                s['done'] = _number(post.get(f'done_{code}', ''))
                s['target'] = 4 if kind == 'quarter' else _number(post.get(f'target_{code}', ''))
            scores[code] = s
    report.scores = scores

    for name in ('fu_target', 'revive_target'):
        new = _number(post.get(name, ''))
        reason = post.get('target_reason', '').strip()
        if new is not None and new != getattr(report, name):
            if reason:
                setattr(report, name, min(new, 500))
                report.target_reason = reason[:300]
            else:
                messages.warning(request, 'هدف بدون نوشتن علت تغییر نکرد.')

    penalties = [p for i, p in enumerate(report.penalties) if not post.get(f'del_penalty_{i}')]
    code = post.get('penalty_type')
    if code in DEDUCTIONS[report.role]:
        label, low, high = DEDUCTIONS[report.role][code]
        points = _number(post.get('penalty_points', ''))
        evidence = post.get('penalty_evidence', '').strip()[:500]
        if not evidence:
            messages.error(request, 'برای جریمه، دلیل و شاهد الزامی است.')
        else:
            points = min(max(points or low, low), high)
            penalties.append({'type': code, 'label': label, 'points': points, 'evidence': evidence})
    report.penalties = penalties
    report.objection_reply = post.get('objection_reply', '').strip()[:2000]


def _month_data(user, year, month):
    start = jdatetime.date(year, month, 1)
    nxt = jdatetime.date(year + month // 12, month % 12 + 1, 1)
    qs = DailyReport.objects.filter(user=user, date__gte=start.togregorian(),
                                    date__lt=nxt.togregorian()).order_by('date')
    days = list(qs)
    for r in days:
        r.jdate = to_persian_date_str(r.date)
    assessed = [r for r in days if r.status == DailyReport.APPROVED]
    averages = {}
    for role, label in ROLES.items():
        scores = [r.final_score for r in assessed if r.role == role]
        if scores:
            averages[label] = round(sum(scores) / len(scores), 2)
    valid = [r.final_score for r in assessed if r.role in ('Reception', 'WorkshopLead')]
    score = (sum(valid) / len(valid)).quantize(Decimal('0.01')) if valid else None
    name, percent = level(score) if score is not None else (None, None)
    pending = sum(r.status in (DailyReport.DRAFT, DailyReport.SUBMITTED) for r in days)
    return {'hours': hours.balance(user, year, month, days), 'averages': averages, 'days': days, 'score': score, 'valid_days': len(valid), 'level': name,
            'percent': percent, 'pending': pending, 'ended': nxt <= jdatetime.date.today()}


@login_required
@group_required(*ALL)
def monthly(request):
    today = jdatetime.date.today()
    year = _number(request.GET.get('year', '')) or today.year
    month = _number(request.GET.get('month', '')) or today.month
    if not (1300 <= year <= 1500 and 1 <= month <= 12):
        year, month = today.year, today.month
    users = staff_users()
    if not user_in_groups(request.user, *EVALUATORS, *OWNERS):
        users = User.objects.filter(pk=request.user.pk)
    rows = []
    for u in users:
        approval = MonthlyApproval.objects.filter(user=u, year=year, month=month).first()
        rows.append(dict(_month_data(u, year, month), user=u, approval=approval))
    return render(request, 'personnel/monthly.html', {
        'rows': rows, 'year': year, 'month': month, 'months': range(1, 13),
        'is_owner': user_in_groups(request.user, *OWNERS),
        'base_bonus': getattr(settings, 'PERSONNEL_BASE_BONUS', None)})


@login_required
@group_required(*OWNERS)
@require_POST
@transaction.atomic
def approve_month(request, user_id, year, month):
    user = get_object_or_404(User.objects.select_for_update(), pk=user_id)
    if not 1 <= month <= 12:
        raise PermissionDenied
    m = _month_data(user, year, month)
    if m['hours']['pending_leave'] or m['hours']['open_entries'] or m['hours']['pending_extra']:
        messages.error(request, 'ابتدا مرخصی‌ها، زمان مازاد و ترددهای باز را تعیین تکلیف کنید.')
    elif m['score'] is None or m['pending'] or not m['ended']:
        messages.error(request, 'ماه باید تمام شده باشد و گزارش بررسی‌نشده نداشته باشد.')
    else:
        MonthlyApproval.objects.get_or_create(user=user, year=year, month=month, defaults=dict(
            score=m['score'], valid_days=m['valid_days'], bonus_percent=m['percent'],
            base_bonus=getattr(settings, 'PERSONNEL_BASE_BONUS', None), approved_by=request.user))
        messages.success(request, 'ماه تأیید و قفل شد.')
    return redirect(f'/personnel/monthly/?year={year}&month={month}')


@login_required
@group_required(*ALL)
def dashboard(request):
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    days = 90 if request.GET.get('days') == '90' else 30
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    qs = DailyReport.objects.filter(date__gte=start).select_related('user').order_by('date')
    if not manager:
        qs = qs.filter(user=request.user)
    reports = list(qs)
    approved = [r for r in reports if r.status == DailyReport.APPROVED]
    avg = round(sum(r.final_score for r in approved) / len(approved), 1) if approved else None

    axes = []
    for role, rubric in RUBRICS.items():
        for title, items in rubric:
            earned = possible = 0
            for r in approved:
                if r.role == role:
                    part = compute(r.scores, [], role, [(title, items)])
                    earned += part['earned']
                    possible += part['applicable']
            if possible:
                axes.append((f'{ROLES[role]} • {title}', round(earned / possible * 100)))
    axes.sort(key=lambda a: a[1])

    # در نبود برنامه، همان پیش‌فرض قبلی اعمال می‌شود.
    staff = staff_users().filter(is_active=True)
    if not manager:
        staff = staff.filter(pk=request.user.pk)
    sent = {(r.user_id, r.date) for r in reports if r.status != DailyReport.DRAFT}
    missing = []
    for u in staff:
        first = DailyReport.objects.filter(user=u).order_by('date').values_list('date', flat=True).first()
        shifts = dict(Shift.objects.filter(user=u, date__range=(start, today)).values_list('date', 'start'))
        leave = set(StaffRequest.objects.filter(user=u, kind='leave', status='approved',
                    date__range=(start, today)).values_list('date', flat=True))
        day = start
        while day < today:
            expected = bool(shifts[day]) if day in shifts else (first and day >= first and day.weekday() != 4)
            if expected and day not in leave and (u.pk, day) not in sent:
                missing.append((u, to_persian_date_str(day)))
            day += timedelta(days=1)

    trend = [(to_persian_date_str(r.date), r.final_score, r.pk) for r in approved]
    issues = []
    labels = {k: l for form in FORMS.values() for _, fields in form for k, l, kind in fields if kind == 'bool'}
    for r in reversed(reports):
        found = [l for k, l in labels.items() if r.data.get(k)]
        if found and r.status != DailyReport.DRAFT:
            issues.append((to_persian_date_str(r.date), '، '.join(found), r.data.get('manager_note'), r.pk))
    submitted = [r for r in reports if r.status != DailyReport.DRAFT]
    # آمار تلفن مشترک است و در گزارش چند پذیرش نباید چند بار جمع شود.
    daily = {r.date: r for r in submitted if r.role == 'Reception'}
    totals = {label: sum(r.data.get(key) or 0 for r in
                         (daily.values() if key.startswith('call_') else submitted))
              for key, label in (('call_answered', 'تماس پاسخ‌داده'), ('call_missed', 'تماس ازدست‌رفته'),
                                 ('orders_new', 'سفارش جدید'), ('orders_delivered', 'تحویل'),
                                 ('fu_calls', 'فالوآپ'), ('revive_calls', 'احیا'))}
    from .attendance import overview
    return render(request, 'personnel/dashboard.html', {
        'overview': overview(staff, reports) if manager else None,
        'days': days, 'avg': avg, 'level': level(avg)[0] if avg is not None else None,
        'approved': len(approved), 'pending': sum(r.status == DailyReport.SUBMITTED for r in reports),
        'objections': sum(bool(r.objection) and not r.objection_reply for r in reports),
        'missing': missing[-15:], 'missing_count': len(missing), 'trend': trend,
        'axes': axes, 'issues': issues[:10], 'totals': totals, 'manager': manager})


@login_required
@group_required(*ALL)
def export_month(request, year, month):
    if not (1300 <= year <= 1500 and 1 <= month <= 12):
        raise PermissionDenied
    users = staff_users()
    if not user_in_groups(request.user, *EVALUATORS, *OWNERS):
        users = users.filter(pk=request.user.pk)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="performance-{year}-{month}.csv"'
    response.write('\ufeff')
    writer = csv.writer(response)
    fields = list(dict.fromkeys((k, l) for form in FORMS.values() for _, fs in form
                                for k, l, kind in fs if kind in ('int', 'money')))
    writer.writerow(['کارمند', 'تاریخ', 'وضعیت', 'نمره'] + [l for _, l in fields])
    for u in users:
        for r in _month_data(u, year, month)['days']:
            writer.writerow([u.get_full_name() or u.username, r.jdate, r.get_status_display(),
                             r.final_score] + [r.data.get(k) for k, _ in fields])
    return response

def _request_notice(send, recipients, **kwargs):
    transaction.on_commit(partial(send, recipients, **kwargs), robust=True)


@login_required
@group_required(*ALL, 'Examiner')
@transaction.atomic
def staff_requests(request):
    manager = user_in_groups(request.user, *EVALUATORS, *OWNERS)
    rows = StaffRequest.objects.select_related('user', 'reviewer').order_by('-created_at')
    if not manager:
        rows = rows.filter(user=request.user)
    if request.method == 'POST':
        post = request.POST
        action = post.get('action')
        url = reverse('personnel:requests')
        if action == 'create':
            kind = post.get('kind')
            day = parse_jalali_date(post.get('date', ''))
            description = post.get('description', '').strip()
            raw = normalize_digits(post.get('estimate', '')).replace(',', '').replace('٬', '').strip()
            estimate = int(raw) if raw.isdecimal() and len(raw) <= 15 else None
            if not day or kind not in dict(StaffRequest.TYPES) or not description:
                messages.error(request, 'نوع، تاریخ شمسی و شرح درخواست را تکمیل کنید.')
            elif kind in ('purchase', 'extra') and (not estimate or (kind == 'extra' and estimate > 1440)):
                messages.error(request, 'مبلغ خرید یا مدت زمان روزانه را به عدد مثبت و معتبر وارد کنید.')
            else:
                if kind == 'extra' and hours.locked(request.user, day):
                    messages.error(request, 'ماه تأیید شده است.')
                    return redirect(url)
                if kind == 'overtime' and hours.overtime_approved(request.user, day):
                    messages.error(request, 'اضافه‌کاری این ماه قبلاً تأیید شده است.')
                    return redirect(url)
                item = StaffRequest(user=request.user, kind=kind, date=day,
                    description=description[:2000], estimate=estimate if kind in ('purchase', 'extra') else None)
                if kind in ('hourly', 'leave'):
                    User.objects.select_for_update().get(pk=request.user.pk)
                    if kind == 'hourly':
                        try:
                            item.start, item.end = [time.fromisoformat(post.get(k, '')) for k in ('start', 'end')]
                            if any(t.tzinfo or t.second or t.microsecond for t in (item.start, item.end)):
                                raise ValueError
                        except ValueError:
                            messages.error(request, 'شروع و پایان را به ساعت و دقیقه وارد کنید.')
                            return redirect(url)
                    error = hours.validate_leave(item)
                    if error:
                        messages.error(request, error)
                        return redirect(url)
                item.save()
                _request_notice(notify_groups, EVALUATORS + OWNERS, title=item.get_kind_display(), message=str(request.user), url=url)
                messages.success(request, 'درخواست برای بررسی ارسال شد.')
                return redirect(url)
        else:
            item = get_object_or_404(StaffRequest.objects.select_for_update(), pk=_number(post.get('id', '')))
            own = item.user_id == request.user.pk
            if manager and not own and item.status == 'pending' and action in ('approved', 'rejected'):
                item.response = post.get('response', '').strip()[:1000]
                if action == 'rejected' and not item.response:
                    messages.error(request, 'علت رد درخواست را بنویسید.')
                    return redirect(url)
                if action == 'approved' and item.kind in ('hourly', 'leave'):
                    User.objects.select_for_update().get(pk=item.user_id)
                    error = hours.validate_leave(item)
                    if error:
                        messages.error(request, error)
                        return redirect(url)
                if action == 'approved' and item.kind == 'overtime':
                    User.objects.select_for_update().get(pk=item.user_id)
                    if hours.overtime_approved(item.user, item.date):
                        messages.error(request, 'اضافه‌کاری این ماه قبلاً تأیید شده است.')
                        return redirect(url)
                    summary = hours.request_hours(item)
                    if summary['provisional'] or summary['overtime'] == '00:00':
                        messages.error(request, 'تأیید اضافه‌کاری به ماه پایان‌یافته، اطلاعات کامل و مانده مثبت نیاز دارد.')
                        return redirect(url)
                    item.result = f"اضافه‌کاری هنگام تأیید {summary['overtime']}"
                item.status, item.reviewer, item.reviewed_at = action, request.user, timezone.now()
                item.save()
                _request_notice(notify_users, [item.user], title=item.get_kind_display(), message=item.get_status_display(), url=url)
            elif own and action == 'complete' and item.kind == 'extra' and item.status == 'approved':
                item.result = post.get('result', '').strip()[:1000]
                try:
                    item.start, item.end = [time.fromisoformat(post.get(k, '')) for k in ('start', 'end')]
                    if (not item.result or item.start.tzinfo or item.end.tzinfo or item.start >= item.end
                            or item.date > timezone.localdate()
                            or (item.date == timezone.localdate() and item.end > timezone.localtime().time())):
                        raise ValueError
                except ValueError:
                    messages.error(request, 'زمان واقعی شروع و پایان در همان روز و نتیجه کار لازم است.')
                    return redirect(url)
                item.status = 'completed'
                item.save()
                _request_notice(notify_users, [item.reviewer], title='ثبت نتیجه زمان مازاد', message=str(item.user), url=url)
            else:
                raise PermissionDenied
            return redirect(url)
    page = Paginator(rows, 25).get_page(request.GET.get('page'))
    for item in page:
        item.jdate = to_persian_date_str(item.date)
        if item.kind == 'overtime':
            item.hours = hours.request_hours(item)
    return render(request, 'personnel/requests.html', dict(page=page, manager=manager,
        types=StaffRequest.TYPES, selected=request.POST.get('kind') or request.GET.get('kind'), today=to_persian_date_str(timezone.localdate())))
