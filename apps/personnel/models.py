from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class DailyReport(models.Model):
    DRAFT, SUBMITTED, APPROVED, INSUFFICIENT = 'draft', 'submitted', 'approved', 'insufficient'
    STATUS = [(DRAFT, 'پیش‌نویس'), (SUBMITTED, 'در انتظار بررسی'),
              (APPROVED, 'تأییدشده'), (INSUFFICIENT, 'فاقد کفایت داده')]
    DAY_TYPES = [('normal', 'عادی'), ('quiet', 'خلوت'), ('busy', 'شلوغ')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='daily_reports')
    date = models.DateField(db_index=True)
    role = models.CharField(max_length=24, default='Reception')
    day_type = models.CharField('وضعیت روز', max_length=10, choices=DAY_TYPES, default='normal')
    start_time = models.TimeField('شروع کار', null=True, blank=True)
    end_time = models.TimeField('پایان کار', null=True, blank=True)
    data = models.JSONField(default=dict, blank=True)          # مقادیر فرم
    system_data = models.JSONField(default=dict, blank=True)   # آمار استخراج‌شده از سیستم
    fu_target = models.PositiveSmallIntegerField('هدف فالوآپ', default=0)
    revive_target = models.PositiveSmallIntegerField('هدف احیا', default=0)
    target_reason = models.CharField('علت تعدیل هدف', max_length=300, blank=True)

    status = models.CharField(max_length=15, choices=STATUS, default=DRAFT, db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    scores = models.JSONField(default=dict, blank=True)
    penalties = models.JSONField(default=list, blank=True)
    coverage = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    final_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    objection = models.TextField('اعتراض / توضیح کارمند', blank=True)
    objection_reply = models.TextField('نتیجه رسیدگی', blank=True)
    history = models.JSONField(default=list, blank=True)       # سابقه تغییرات

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'date'], name='uniq_report_user_date')]
        ordering = ['-date']
        verbose_name = 'گزارش روزانه'
        verbose_name_plural = 'گزارش‌های روزانه'

    def __str__(self):
        return f'{self.user} - {self.date}'


class MonthlyApproval(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='monthly_scores')
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    score = models.DecimalField(max_digits=5, decimal_places=2)
    valid_days = models.PositiveSmallIntegerField()
    bonus_percent = models.PositiveSmallIntegerField()
    base_bonus = models.DecimalField(max_digits=14, decimal_places=0, null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    approved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'year', 'month'], name='uniq_month_user')]
        verbose_name = 'تأیید ماهانه'
        verbose_name_plural = 'تأییدهای ماهانه'

    @property
    def bonus_amount(self):
        return None if self.base_bonus is None else self.base_bonus * self.bonus_percent / 100

class StaffRequest(models.Model):
    TYPES = [('extra', 'زمان مازاد روزانه'), ('overtime', 'بررسی اضافه‌کاری ماهانه'),
             ('purchase', 'خرید'), ('leave', 'مرخصی روزانه'), ('hourly', 'مرخصی ساعتی'), ('other', 'سایر درخواست‌ها')]
    STATES = [('pending', 'در انتظار بررسی'), ('approved', 'تأیید شده'),
              ('rejected', 'رد شده'), ('completed', 'نتیجه ثبت شد')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=TYPES)
    date = models.DateField()
    description = models.TextField()
    estimate = models.PositiveBigIntegerField(null=True)
    status = models.CharField(max_length=12, choices=STATES, default='pending')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name='+')
    response = models.TextField(blank=True)
    start = models.TimeField(null=True)
    end = models.TimeField(null=True)
    result = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True)


class Shift(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    date = models.DateField()
    start = models.TimeField(null=True)
    end = models.TimeField(null=True)
    planner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'date'], name='personnel_shift_day'),
            models.CheckConstraint(
                condition=(models.Q(start__isnull=True, end__isnull=True) |
                           models.Q(start__isnull=False, end__isnull=False, end__gt=models.F('start'))),
                name='personnel_shift_range'),
        ]


class Assignment(models.Model):
    STATES = [('open', 'واگذار شده'), ('doing', 'در حال انجام'),
              ('review', 'منتظر بررسی'), ('done', 'تأیید شده'), ('cancelled', 'لغو شده')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    manager = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    routine_key = models.CharField(max_length=100, unique=True, null=True)
    source_url = models.CharField(max_length=300, blank=True)
    title = models.CharField(max_length=180)
    instructions = models.TextField(blank=True)
    due = models.DateField()
    urgent = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=STATES, default='open')
    result = models.TextField(blank=True)
    feedback = models.TextField(blank=True)
    submitted = models.DateField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due', '-urgent', '-pk']

class Attendance(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    date = models.DateField(db_index=True)
    start = models.TimeField()
    end = models.TimeField(null=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                  null=True, related_name='+')
    reason = models.CharField(max_length=400, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ['-date', '-start']
        constraints = [
            models.UniqueConstraint(fields=['user'], condition=models.Q(end__isnull=True),
                                    name='personnel_one_open_attendance'),
            models.CheckConstraint(condition=models.Q(end__isnull=True) | models.Q(end__gt=models.F('start')),
                                   name='personnel_attendance_times'),
        ]

class EmployeeProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    code = models.CharField(max_length=32, unique=True)
    job = models.CharField(max_length=100)
    phone = models.CharField(max_length=24, blank=True)
    hired = models.DateField()
    contract = models.CharField(max_length=100, blank=True)


class AnnualPolicy(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    year = models.PositiveSmallIntegerField()
    allowance = models.PositiveIntegerField()  # minutes
    late_grace = models.PositiveSmallIntegerField(default=0)
    early_grace = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'year'], name='personnel_year_policy')]


class Payroll(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    salary = models.PositiveBigIntegerField()
    overtime_rate = models.PositiveBigIntegerField()
    bonus_base = models.PositiveBigIntegerField()
    additions = models.PositiveBigIntegerField(default=0)
    deductions = models.PositiveBigIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True)
    snapshot = models.JSONField(default=dict)
    approved_at = models.DateTimeField(null=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                    null=True, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'year', 'month'], name='personnel_pay_month')]



class PayrollRule(models.Model):
    year = models.PositiveSmallIntegerField('سال شمسی', validators=[MinValueValidator(1300), MaxValueValidator(1500)])
    month = models.PositiveSmallIntegerField('از ابتدای ماه', validators=[MinValueValidator(1), MaxValueValidator(12)])
    source = models.CharField('مرجع و شماره مصوبه', max_length=250)
    enabled = models.BooleanField('تأیید و فعال‌سازی', default=False)
    exemption = models.PositiveBigIntegerField('معافیت ماهانه مالیات (تومان)', default=0)
    insurance_floor = models.PositiveBigIntegerField('حداقل پایه بیمه (تومان)', default=0)
    insurance_cap = models.PositiveBigIntegerField('سقف پایه بیمه (تومان، خالی یعنی نامحدود)', blank=True, null=True)
    deductible = models.DecimalField('درصد بیمه کارمند قابل کسر از پایه مالیات', max_digits=7, decimal_places=4,
        default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'مقررات ماهانه حقوق'
        verbose_name_plural = 'نرخ بیمه، مالیات و کسورات حقوق'
        ordering = ['-year', '-month']
        constraints = [models.UniqueConstraint(fields=['year','month'], name='unique_payroll_rule_start')]

    def __str__(self):
        return f'{self.year}/{self.month} • {self.source}'


class Charge(models.Model):
    TYPES = [('employee','بیمه کارمند'), ('employer','بیمه کارفرما'), ('tax','مالیات پلکانی'),
             ('other','سایر کسورات قانونی')]
    rule = models.ForeignKey(PayrollRule, related_name='charges', on_delete=models.CASCADE)
    kind = models.CharField('نوع', max_length=12, choices=TYPES)
    title = models.CharField('عنوان', max_length=80)
    rate = models.DecimalField('درصد', max_digits=7, decimal_places=4,
        validators=[MinValueValidator(0), MaxValueValidator(100)])
    amount = models.PositiveBigIntegerField('مبلغ ثابت سایر کسورات', default=0)
    threshold = models.PositiveBigIntegerField('شروع پله پس از معافیت', default=0)
    salary = models.BooleanField('حقوق', default=True)
    extra = models.BooleanField('اضافه‌کاری', default=True)
    bonus = models.BooleanField('پاداش', default=True)
    additions = models.BooleanField('مزایا', default=True)

    class Meta:
        verbose_name = 'ردیف محاسبه'
        verbose_name_plural = 'ردیف‌های ماهانه به تومان'
        ordering = ['kind', 'threshold', 'pk']

