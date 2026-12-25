from datetime import time
from decimal import Decimal, InvalidOperation

import jdatetime
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required, user_in_groups
from apps.reception.utils import normalize_digits, parse_jalali_date, to_persian_date_str

from . import autofill
from .models import DailyReport, MonthlyApproval
from .rubric import MONEY_KEYS, PENALTIES, RUBRIC, SECTIONS
from .scoring import compute, level

STAFF = ('Reception',)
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
    return int(n) if n.is_finite() and n >= 0 else None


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
    j = jdatetime.date.fromgregorian(date=report.date)
    return MonthlyApproval.objects.filter(user=report.user, year=j.year, month=j.month).exists()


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
        report = DailyReport(user=request.user, date=day, **_defaults(day))
        report.system_data = autofill.collect(day, request.user)
        report.data = dict(report.system_data)

    if request.method == 'POST':
        report.system_data = autofill.collect(day, request.user)
        data = {}
        for _, fields in SECTIONS:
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
        submit = request.POST.get('action') == 'submit'
        if submit:
            report.status = DailyReport.SUBMITTED
            report.submitted_at = timezone.now()
        _log(report, request.user, 'submit' if submit else 'save')
        report.save()
        messages.success(request, 'گزارش برای بررسی ارسال شد.' if submit else 'پیش‌نویس ذخیره شد.')
        if submit:
            return redirect('personnel:detail', pk=report.pk)
        return redirect(request.get_full_path())

    sections = [(title, [(k, lbl, kind, report.data.get(k), report.system_data.get(k))
                         for k, lbl, kind in fields]) for title, fields in SECTIONS]
    return render(request, 'personnel/report_form.html', {
        'report': report, 'sections': sections, 'jdate': to_persian_date_str(day),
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
                result = compute(report.scores, report.penalties)
                if result['missing']:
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
        messages.success(request, 'ثبت شد.')
        return redirect('personnel:detail', pk=pk)

    d = report.data
    values = []
    for title, fields in SECTIONS:
        rows = []
        for k, lbl, kind in fields:
            v = d.get(k)
            sys = report.system_data.get(k)
            if v not in (None, '', False):
                rows.append((lbl, v, kind, sys if sys is not None and sys != v else None))
        if rows:
            values.append((title, rows))

    # پیشنهاد خودکار برای آیتم‌های سهمیه‌ای
    suggest = {'fu1': (d.get('fu_calls'), report.fu_target),
               'rv2': (d.get('revive_calls'), report.revive_target)}
    rubric = []
    for title, items in RUBRIC:
        rows = []
        for code, label, mx, kind in items:
            s = report.scores.get(code)
            if s is None:
                done, target = suggest.get(code, (None, None))
                s = {'done': done, 'target': target}
            rows.append((code, label, mx, kind, s))
        rubric.append((title, rows))

    return render(request, 'personnel/report_detail.html', {
        'report': report, 'jdate': to_persian_date_str(report.date), 'values': values,
        'money_total': sum(d.get(k) or 0 for k in MONEY_KEYS), 'rubric': rubric,
        'penalty_types': PENALTIES, 'can_review': can_review,
        'can_object': owner_of_report and report.status != DailyReport.DRAFT,
        'result': compute(report.scores, report.penalties) if report.scores else None})


def _apply_review(report, request):
    post = request.POST
    scores = {}
    for _, items in RUBRIC:
        for code, _label, _mx, kind in items:
            s = {'na': bool(post.get(f'na_{code}')), 'note': post.get(f'note_{code}', '').strip()[:300]}
            if kind == 'check':
                s['v'] = post.get(f'v_{code}', '')
            else:
                s['done'] = _number(post.get(f'done_{code}', ''))
                s['target'] = _number(post.get(f'target_{code}', ''))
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
    if code in PENALTIES:
        label, low, high = PENALTIES[code]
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
    valid = [r.final_score for r in days if r.status == DailyReport.APPROVED]
    score = (sum(valid) / len(valid)).quantize(Decimal('0.01')) if valid else None
    name, percent = level(score) if score is not None else (None, None)
    pending = sum(r.status in (DailyReport.DRAFT, DailyReport.SUBMITTED) for r in days)
    return {'days': days, 'score': score, 'valid_days': len(valid), 'level': name,
            'percent': percent, 'pending': pending, 'ended': nxt <= jdatetime.date.today()}


@login_required
@group_required(*ALL)
def monthly(request):
    from django.contrib.auth.models import User
    today = jdatetime.date.today()
    year = _number(request.GET.get('year', '')) or today.year
    month = _number(request.GET.get('month', '')) or today.month
    if not (1300 <= year <= 1500 and 1 <= month <= 12):
        year, month = today.year, today.month
    users = User.objects.filter(groups__name__iexact='Reception')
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
def approve_month(request, user_id, year, month):
    from django.contrib.auth.models import User
    user = get_object_or_404(User, pk=user_id)
    if not 1 <= month <= 12:
        raise PermissionDenied
    m = _month_data(user, year, month)
    if m['score'] is None or m['pending'] or not m['ended']:
        messages.error(request, 'ماه باید تمام شده باشد و گزارش بررسی‌نشده نداشته باشد.')
    else:
        MonthlyApproval.objects.get_or_create(user=user, year=year, month=month, defaults=dict(
            score=m['score'], valid_days=m['valid_days'], bonus_percent=m['percent'],
            base_bonus=getattr(settings, 'PERSONNEL_BASE_BONUS', None), approved_by=request.user))
        messages.success(request, 'ماه تأیید و قفل شد.')
    return redirect(f'/personnel/monthly/?year={year}&month={month}')
