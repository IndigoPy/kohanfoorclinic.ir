import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from apps.core.decorators import group_required, user_in_groups
from apps.reception.utils import parse_jalali_date, to_persian_date_str
from . import hours
from .charges import deductions
from .models import AnnualPolicy, EmployeeProfile, MonthlyApproval, Payroll
from .roles import staff_users
from .views import ALL, EVALUATORS, OWNERS, _month_data, _number


def calculate(pay, month, approval, overtime_ok):
    h = month['hours']
    reasons = []
    if h['provisional']:
        reasons.append('ماه پایان نیافته یا اطلاعات کارکرد کامل نیست.')
    if month['pending']:
        reasons.append('گزارش بررسی‌نشده وجود دارد.')
    if approval and approval.base_bonus is not None and pay.bonus_base != approval.base_bonus:
        reasons.append('پاداش هدف با مبلغ تأییدشده ماه یکسان نیست.')
    if pay.bonus_base and not approval:
        reasons.append('درصد پاداش ماه هنوز تأیید نشده است.')
    if h['overtime_minutes'] and not overtime_ok:
        reasons.append('اضافه‌کاری ماه تأیید نشده است.')
    percent = approval.bonus_percent if approval else month['percent'] or 0
    bonus = (pay.bonus_base * percent + 50) // 100
    extra = (h['overtime_minutes'] * pay.overtime_rate + 30) // 60 if h['overtime'] else 0
    income = dict(salary=pay.salary, extra=extra, bonus=bonus, additions=pay.additions)
    gross = sum(income.values())
    try:
        legal = deductions(pay.year, pay.month, income)
    except ValidationError as error:
        reasons.extend(error.messages)
        legal = None
    total = gross - pay.deductions - (legal['withheld'] if legal else 0)
    if total < 0:
        reasons.append('کسورات از مجموع دریافتی بیشتر است.')
    return dict(gross=gross, legal=legal, percent=percent, bonus=bonus, extra=extra, total=total, reasons=reasons,
                **{k: h[k] for k in ('worked','required','overtime','late','early','hourly')})


def read_amount(post, name, maximum=10**14-1):
    value = _number(post.get(name, ''))
    if value is None or value > maximum:
        raise ValueError('مقادیر عددی باید صحیح، نامنفی و در محدوده مجاز باشند.')
    return value


@never_cache
@login_required
@group_required(*ALL)
@transaction.atomic
def record(request):
    owner = user_in_groups(request.user, *OWNERS)
    manager = owner or user_in_groups(request.user, *EVALUATORS)
    staff = staff_users().order_by('username')
    user = request.user
    if manager:
        uid = _number(request.GET.get('user', ''))
        user = get_object_or_404(staff, pk=uid) if uid else staff.first()
        if not user:
            messages.info(request, 'پرسنلی برای نمایش وجود ندارد.')
            return redirect('personnel:list')
    now = jdatetime.date.fromgregorian(date=timezone.localdate())
    year = _number(request.GET.get('year', '')) or now.year
    month = _number(request.GET.get('month', '')) or now.month
    if not 1300 <= year <= 1500 or not 1 <= month <= 12:
        return redirect('personnel:record')
    if request.method == 'POST':
        User.objects.select_for_update().get(pk=user.pk)
    period = dict(user=user, year=year, month=month)
    profile = EmployeeProfile.objects.filter(user=user).first()
    policy = AnnualPolicy.objects.filter(user=user, year=year).first()
    pay = Payroll.objects.filter(**period).first() if owner or user == request.user else None
    data = _month_data(user, year, month)
    approval = MonthlyApproval.objects.filter(**period).first()
    start = hours.bounds(year, month)[0]
    slip = None
    if pay and (owner or pay.approved_at):
        slip = pay.snapshot or calculate(pay, data, approval, hours.overtime_approved(user, start))
    if request.method == 'POST':
        post = request.POST
        action = post.get('action')
        try:
            if action == 'profile' and manager:
                code, job = post.get('code','').strip(), post.get('job','').strip()
                hired = parse_jalali_date(post.get('hired',''))
                if not code or len(code)>32 or not job or not hired:
                    raise ValueError('کد، عنوان شغلی و تاریخ استخدام معتبر لازم است.')
                if EmployeeProfile.objects.exclude(user=user).filter(code=code).exists():
                    raise ValueError('کد پرسنلی تکراری است.')
                EmployeeProfile.objects.update_or_create(user=user, defaults=dict(
                    code=code, job=job[:100], hired=hired, phone=post.get('phone','')[:24],
                    contract=post.get('contract','')[:100]))
            elif action == 'policy' and manager:
                AnnualPolicy.objects.update_or_create(user=user, year=year, defaults=dict(
                    allowance=60*read_amount(post,'quota',8784)+read_amount(post,'minutes',59),
                    late_grace=read_amount(post,'late',1440), early_grace=read_amount(post,'early',1440)))
            elif owner and action in ('save','final') and not (pay and pay.approved_at):
                if action == 'save':
                    amounts = {key: read_amount(post,key) for key in
                               ('salary','bonus_base','overtime_rate','additions','deductions')}
                    note = post.get('note','').strip()[:500]
                    if (amounts['additions'] or amounts['deductions']) and not note:
                        raise ValueError('برای مزایا یا کسورات توضیح بنویسید.')
                    Payroll.objects.update_or_create(**period, defaults=dict(amounts, note=note))
                else:
                    if not slip or slip['reasons'] or not profile or not policy or user == request.user:
                        raise ValueError('ابتدا پرونده، قواعد سال و کارکرد را تکمیل کنید. تأیید فیش خودتان مجاز نیست.')
                    pay.snapshot, pay.approved_at, pay.approved_by = slip, timezone.now(), request.user
                    pay.save()
            else:
                raise PermissionDenied
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'تغییرات ثبت شد.')
            return redirect(request.get_full_path())
    return render(request, 'personnel/record.html', dict(person=user, staff=staff, manager=manager,
        owner=owner, year=year, month=month, months=range(1,13), profile=profile, policy=policy,
        hired=to_persian_date_str(profile.hired) if profile else '',
        quota=policy.allowance//60 if policy else '', minutes=policy.allowance%60 if policy else 0,
        leave=hours.annual_leave(user, year, policy), hours=data['hours'],
        pay=pay if slip else None, slip=slip, approval=approval))
