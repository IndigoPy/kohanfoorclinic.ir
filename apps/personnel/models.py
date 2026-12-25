from django.conf import settings
from django.db import models


class DailyReport(models.Model):
    DRAFT, SUBMITTED, APPROVED, INSUFFICIENT = 'draft', 'submitted', 'approved', 'insufficient'
    STATUS = [(DRAFT, 'پیش‌نویس'), (SUBMITTED, 'در انتظار بررسی'),
              (APPROVED, 'تأییدشده'), (INSUFFICIENT, 'فاقد کفایت داده')]
    DAY_TYPES = [('normal', 'عادی'), ('quiet', 'خلوت'), ('busy', 'شلوغ')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='daily_reports')
    date = models.DateField(db_index=True)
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
