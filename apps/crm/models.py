# apps/crm/models.py
import jdatetime
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.core.validators import MaxValueValidator, MinValueValidator
import secrets

_FA_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')

# نوع رویداد: (عنوان، دسته، آیکون، رنگ بوت‌استرپ)
# نوع رویداد عمداً choices ندارد تا با اضافه‌شدن نوع جدید نیازی به migration نباشد.
EVENT_TYPES = {
    # تماس و پیامک
    'call_in':            ('تماس ورودی',               'call',        'fa-phone-volume',   'success'),
    'call_out':           ('تماس خروجی',               'call',        'fa-phone',          'primary'),
    'call_missed':        ('تماس بی‌پاسخ (ورودی)',     'call',        'fa-phone-slash',    'danger'),
    'call_no_answer':     ('تماس خروجی بدون پاسخ',     'call',        'fa-phone-slash',    'warning'),
    'sms_out':            ('پیامک ارسال‌شده',          'sms',         'fa-paper-plane',    'primary'),
    'sms_in':             ('پیامک دریافتی',            'sms',         'fa-comment-dots',   'success'),
    'contact_in_person':  ('مذاکره حضوری',             'call',        'fa-handshake',      'info'),
    # نوبت
    'appointment_created':        ('ثبت نوبت',             'appointment', 'fa-calendar-plus',  'info'),
    'appointment_status_changed': ('تغییر وضعیت نوبت',     'appointment', 'fa-calendar-check', 'info'),
    'appointment_updated':        ('ویرایش نوبت',          'appointment', 'fa-calendar-alt',   'secondary'),
    'appointment_deleted':        ('حذف نوبت',             'appointment', 'fa-calendar-times', 'danger'),
    # پرونده
    'file_created':       ('تشکیل پرونده',             'file',        'fa-folder-plus',    'success'),
    'file_updated':       ('ویرایش پرونده',            'file',        'fa-folder-open',    'secondary'),
    'document_uploaded':  ('بارگذاری مدرک',            'file',        'fa-file-upload',    'secondary'),
    'tag_added':          ('افزودن برچسب',             'file',        'fa-tag',            'info'),
    'tag_removed':        ('حذف برچسب',                'file',        'fa-tag',            'secondary'),
    'visit_fee_paid': ('حق ویزیت', 'finance', 'fa-user-md', 'success'),
    # بالینی
    'exam_created':       ('ثبت معاینه',               'clinical',    'fa-stethoscope',    'primary'),
    'exam_updated':       ('ویرایش معاینه',            'clinical',    'fa-stethoscope',    'secondary'),
    # سفارش
    'order_created':          ('ثبت سفارش',                    'order', 'fa-shopping-cart', 'primary'),
    'order_updated':          ('ویرایش سفارش',                 'order', 'fa-edit',          'secondary'),
    'measurement_requested':  ('ارسال برای اندازه‌گیری',       'order', 'fa-ruler-combined','warning'),
    'measurement_completed':  ('تکمیل اندازه‌گیری',            'order', 'fa-ruler-combined','success'),
    'measurement_returned':   ('برگشت اندازه‌گیری به پذیرش',   'order', 'fa-undo',          'danger'),
    # تولید
    'item_status_changed':    ('تغییر مرحله ساخت',             'production', 'fa-cube',     'dark'),
    'order_delivered':        ('تحویل به مراجع',               'production', 'fa-box-open', 'success'),
    # مالی (به‌طور پیش‌فرض در خط زمانی اصلی نمایش داده نمی‌شود)
    'payment_added':      ('ثبت پرداخت',               'finance',     'fa-wallet',         'success'),
    'invoice_issued':     ('صدور فاکتور',              'finance',     'fa-file-invoice',   'secondary'),
    'patient_stage_changed': ('تغییر مرحله پرونده',     'file',        'fa-exchange-alt',   'info'),
    'exam_deleted':       ('حذف معاینه',               'clinical',    'fa-trash-alt',      'danger'),
    'order_ready':        ('سفارش آماده تحویل',        'production',  'fa-check-circle',   'success'),
    'order_cancelled':    ('لغو سفارش',                'order',       'fa-ban',            'danger'),
    'payment_edited':     ('ویرایش پرداخت',            'finance',     'fa-edit',           'warning'),
    'payment_deleted':    ('حذف پرداخت',               'finance',     'fa-trash-alt',      'danger'),
    # پیگیری
    'followup_created':   ('ایجاد پیگیری',             'followup',    'fa-bell',           'warning'),
    'followup_done':      ('انجام پیگیری',             'followup',    'fa-check-circle',   'success'),
    'followup_snoozed':   ('به تعویق افتادن پیگیری',   'followup',    'fa-clock',          'secondary'),
    'followup_cancelled': ('لغو پیگیری',               'followup',    'fa-ban',            'secondary'),
    'satisfaction_recorded': ('ثبت رضایت‌سنجی',        'followup',    'fa-star',           'warning'),
    # دستی
    'note':               ('یادداشت',                  'note',        'fa-sticky-note',    'warning'),
}

CATEGORY_LABELS = {
    'call': 'تماس و ارتباط',
    'sms': 'پیامک',
    'appointment': 'نوبت',
    'file': 'پرونده',
    'clinical': 'معاینه',
    'order': 'سفارش',
    'production': 'تولید',
    'finance': 'مالی',
    'note': 'یادداشت',
    'followup': 'پیگیری',
}

# انواعی که کاربر می‌تواند دستی ثبت کند
MANUAL_EVENT_TYPES = [
    'call_out', 'call_no_answer', 'call_in',
    'sms_out', 'sms_in', 'contact_in_person', 'note',
]
# انواعی که «با چه کسی صحبت شد» و شماره برایشان معنا دارد
COMMUNICATION_TYPES = {
    'call_in', 'call_out', 'call_missed', 'call_no_answer',
    'sms_out', 'sms_in', 'contact_in_person',
}


class PatientEvent(models.Model):
    """رویداد روی پرونده؛ فقط‌افزودنی (گذشته: چه اتفاقی افتاد)."""

    SOURCE_SYSTEM = 'system'
    SOURCE_MANUAL = 'manual'
    SOURCE_PHONE_SYNC = 'phone_sync'
    SOURCE_CHOICES = [
        (SOURCE_SYSTEM, 'خودکار (سیستم)'),
        (SOURCE_MANUAL, 'ثبت دستی'),
        (SOURCE_PHONE_SYNC, 'همگام‌سازی گوشی'),
    ]

    SPOKE_PATIENT = 'patient'
    SPOKE_PARENT = 'parent'
    SPOKE_RELATIVE = 'relative'
    SPOKE_OTHER = 'other'
    SPOKE_WITH_CHOICES = [
        (SPOKE_PATIENT, 'خود مراجع'),
        (SPOKE_PARENT, 'والدین / سرپرست'),
        (SPOKE_RELATIVE, 'یکی از نزدیکان'),
        (SPOKE_OTHER, 'سایر'),
    ]

    # patient برای رویدادهای پیامک/تماسِ بدون پرونده (فاز ۴) خالی‌شدنی است
    patient = models.ForeignKey(
        'reception.Patient', on_delete=models.CASCADE,
        related_name='crm_events', null=True, blank=True, verbose_name='بیمار')
    appointment = models.ForeignKey(
        'appointments.Appointment', on_delete=models.SET_NULL,
        related_name='crm_events', null=True, blank=True, verbose_name='نوبت')
    order = models.ForeignKey(
        'reception.Order', on_delete=models.SET_NULL,
        related_name='crm_events', null=True, blank=True, verbose_name='سفارش')

    event_type = models.CharField(max_length=40, db_index=True, verbose_name='نوع رویداد')
    category = models.CharField(max_length=20, db_index=True, blank=True, verbose_name='دسته')
    title = models.CharField(max_length=200, blank=True, verbose_name='عنوان')
    description = models.TextField(blank=True, verbose_name='توضیحات')

    occurred_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='زمان وقوع')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='زمان ثبت')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='crm_events', verbose_name='ثبت‌کننده')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES,
                              default=SOURCE_SYSTEM, verbose_name='منبع')

    contact_phone = models.CharField(max_length=20, blank=True, verbose_name='شماره تماس')
    spoke_with = models.CharField(max_length=20, choices=SPOKE_WITH_CHOICES,
                                  blank=True, verbose_name='صحبت با')

    data = models.JSONField(default=dict, blank=True, verbose_name='جزئیات')
    # برای جلوگیری از ثبت تکراری (backfill، همگام‌سازی گوشی). مثال: "appt:12:status:confirmed:1718..."
    dedupe_key = models.CharField(max_length=120, null=True, blank=True, unique=True)
    # رویداد تماس/پیامکِ شماره‌ی مشترک که هنوز پرونده‌اش تعیین نشده (صف تعیین تکلیف)
    needs_review = models.BooleanField(default=False, db_index=True, verbose_name='نیازمند تعیین تکلیف')

    class Meta:
        verbose_name = 'رویداد پرونده'
        verbose_name_plural = 'رویدادهای پرونده'
        ordering = ['-occurred_at', '-id']
        indexes = [
            models.Index(fields=['patient', '-occurred_at']),
            models.Index(fields=['patient', 'category']),
        ]

    def __str__(self):
        return f'{self.type_label} - {self.patient_id}'

    def save(self, *args, **kwargs):
        if not self.category:
            self.category = self._meta_tuple[1]
        if not self.title:
            self.title = self.type_label
        super().save(*args, **kwargs)

    @property
    def _meta_tuple(self):
        return EVENT_TYPES.get(self.event_type, (self.event_type, 'note', 'fa-circle', 'secondary'))

    @property
    def type_label(self):
        return self._meta_tuple[0]

    @property
    def icon(self):
        return self._meta_tuple[2]

    @property
    def color(self):
        return self._meta_tuple[3]

    @property
    def is_manual(self):
        return self.source == self.SOURCE_MANUAL

    @property
    def jalali_date(self):
        local = timezone.localtime(self.occurred_at)
        return jdatetime.date.fromgregorian(date=local.date()).strftime('%Y/%m/%d').translate(_FA_DIGITS)

    @property
    def jalali_time(self):
        return timezone.localtime(self.occurred_at).strftime('%H:%M').translate(_FA_DIGITS)



# ═════════════════════════════ پیگیری (آینده: چه باید بشود) ═════════════════════════════

FOLLOWUP_REASONS = {
    'call_back': 'تماس مجدد با مراجع',
    'no_show': 'پیگیری عدم حضور در نوبت',
    'post_exam': 'پیگیری تصمیم پس از معاینه',
    'ready_delivery': 'هماهنگی تحویل (سفارش آماده)',
    'satisfaction': 'رضایت‌سنجی پس از تحویل',
    'payment': 'پیگیری تسویه مانده',
    'documents': 'تکمیل مدارک / اطلاعات',
    'reactivation': 'بازفعال‌سازی مراجع',
    'complaint': 'پیگیری نارضایتی',
    'next_exam': 'یادآوری معاینه بعدی',
    'other': 'سایر',
}


class FollowUp(models.Model):
    STATUS_OPEN = 'open'
    STATUS_DONE = 'done'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'باز'),
        (STATUS_DONE, 'انجام‌شده'),
        (STATUS_CANCELLED, 'لغو‌شده'),
    ]
    PRIORITY_NORMAL = 'normal'
    PRIORITY_HIGH = 'high'
    PRIORITY_CHOICES = [(PRIORITY_NORMAL, 'عادی'), (PRIORITY_HIGH, 'مهم')]
    SOURCE_MANUAL = 'manual'
    SOURCE_AUTO = 'auto'
    SOURCE_CHOICES = [(SOURCE_MANUAL, 'دستی'), (SOURCE_AUTO, 'خودکار')]

    # patient برای پیگیری‌های خودکارِ نوبت‌های بدون پرونده (فاز ۴) خالی‌شدنی است
    patient = models.ForeignKey(
        'reception.Patient', on_delete=models.CASCADE, related_name='followups',
        null=True, blank=True, verbose_name='بیمار')
    contact_name = models.CharField(max_length=200, blank=True, verbose_name='نام مخاطب (بدون پرونده)')
    contact_phone = models.CharField(max_length=20, blank=True, verbose_name='شماره مخاطب')
    appointment = models.ForeignKey(
        'appointments.Appointment', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='followups', verbose_name='نوبت')
    order = models.ForeignKey(
        'reception.Order', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='followups', verbose_name='سفارش')

    reason = models.CharField(max_length=30, db_index=True, verbose_name='دلیل')
    description = models.TextField(blank=True, verbose_name='توضیحات')
    due_date = models.DateField(db_index=True, verbose_name='سررسید')
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES,
                                default=PRIORITY_NORMAL, verbose_name='اولویت')
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='assigned_followups', verbose_name='مسئول')

    status = models.CharField(max_length=10, choices=STATUS_CHOICES,
                              default=STATUS_OPEN, db_index=True, verbose_name='وضعیت')
    result_note = models.TextField(blank=True, verbose_name='نتیجه / دلیل لغو')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='زمان بسته‌شدن')
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='completed_followups', verbose_name='بسته‌کننده')
    snooze_count = models.PositiveSmallIntegerField(default=0, verbose_name='تعداد تعویق')

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_followups', verbose_name='ایجادکننده')
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default=SOURCE_MANUAL)
    # برای قوانین خودکار فاز ۴: از ساخت پیگیری تکراری جلوگیری می‌کند
    auto_key = models.CharField(max_length=120, null=True, blank=True, unique=True)

    class Meta:
        verbose_name = 'پیگیری'
        verbose_name_plural = 'پیگیری‌ها'
        ordering = ['due_date', 'priority', 'id']
        indexes = [
            models.Index(fields=['status', 'due_date']),
            models.Index(fields=['assigned_to', 'status']),
        ]

    def __str__(self):
        return f'{self.reason_label} - {self.due_date}'

    @property
    def reason_label(self):
        return FOLLOWUP_REASONS.get(self.reason, self.reason)

    @property
    def display_name(self):
        if self.patient_id:
            return self.patient.full_name
        return self.contact_name or self.contact_phone or '—'

    @property
    def days_left(self):
        return (self.due_date - timezone.localdate()).days

    @property
    def state(self):
        if self.status != self.STATUS_OPEN:
            return self.status
        d = self.days_left
        return 'overdue' if d < 0 else 'today' if d == 0 else 'upcoming'

    @property
    def due_color(self):
        return {'overdue': 'danger', 'today': 'warning', 'upcoming': 'info',
                'done': 'success', 'cancelled': 'secondary'}[self.state]

    @property
    def due_label(self):
        if self.status == self.STATUS_DONE:
            return 'انجام شد'
        if self.status == self.STATUS_CANCELLED:
            return 'لغو شد'
        d = self.days_left
        if d < 0:
            return f'{abs(d)} روز تأخیر'.translate(_FA_DIGITS)
        if d == 0:
            return 'امروز'
        if d == 1:
            return 'فردا'
        return f'{d} روز دیگر'.translate(_FA_DIGITS)

    @property
    def jalali_due(self):
        return (jdatetime.date.fromgregorian(date=self.due_date)
                .strftime('%Y/%m/%d').translate(_FA_DIGITS))

    @property
    def jalali_completed(self):
        if not self.completed_at:
            return ''
        local = timezone.localtime(self.completed_at)
        d = jdatetime.date.fromgregorian(date=local.date()).strftime('%Y/%m/%d')
        return f'{d} {local.strftime("%H:%M")}'.translate(_FA_DIGITS)

# ═════════════════════════════ قالب پیامک ═════════════════════════════

class MessageTemplate(models.Model):
    CATEGORY_CHOICES = [
        ('reminder', 'یادآوری نوبت'),
        ('change', 'تغییر نوبت'),
        ('cancel', 'لغو نوبت'),
        ('delivery', 'تحویل'),
        ('general', 'عمومی'),
    ]

    key = models.SlugField(
        max_length=50, unique=True, verbose_name='کلید',
        help_text='شناسه‌ی داخلی. قالب «reminder_tomorrow» توسط یادآوری خودکار استفاده می‌شود؛ تغییرش ندهید.')
    title = models.CharField(max_length=100, verbose_name='عنوان (نمایش در مودال)')
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES,
                                default='general', verbose_name='دسته')
    body = models.TextField(
        verbose_name='متن پیامک',
        help_text='متغیرها: {name} نام مراجع، {date} تاریخ نوبت، {time} ساعت نوبت، '
                  '{clinic} نام کلینیک، {type} نوع نوبت')
    is_active = models.BooleanField(default=True, verbose_name='فعال')
    sort_order = models.PositiveSmallIntegerField(default=100, verbose_name='ترتیب نمایش')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'قالب پیامک'
        verbose_name_plural = 'قالب‌های پیامک'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.title
    
# ═════════════════════════════ برچسب مراجع ═════════════════════════════

class PatientTag(models.Model):
    name = models.CharField(max_length=40, unique=True, verbose_name='نام برچسب')
    color = models.CharField(max_length=7, default='#6366f1', verbose_name='رنگ')
    is_active = models.BooleanField(default=True, verbose_name='فعال')
    sort_order = models.PositiveSmallIntegerField(default=100, verbose_name='ترتیب')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'برچسب مراجع'
        verbose_name_plural = 'برچسب‌های مراجع'
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name


class PatientTagAssignment(models.Model):
    patient = models.ForeignKey('reception.Patient', on_delete=models.CASCADE,
                                related_name='crm_tags', verbose_name='بیمار')
    tag = models.ForeignKey(PatientTag, on_delete=models.CASCADE,
                            related_name='assignments', verbose_name='برچسب')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['patient', 'tag'], name='uniq_patient_tag')]

    def __str__(self):
        return f'{self.patient_id} ← {self.tag_id}'
    
# ═════════════════════════════ رضایت‌سنجی ═════════════════════════════

class SatisfactionResponse(models.Model):
    CHANNEL_CHOICES = [
        ('call', 'تماس تلفنی'),
        ('sms', 'پیامک'),
        ('in_person', 'حضوری'),
        ('link', 'لینک نظرسنجی'),
    ]

    patient = models.ForeignKey(
        'reception.Patient', on_delete=models.CASCADE,
        related_name='satisfaction_responses', verbose_name='بیمار')
    order = models.ForeignKey(
        'reception.Order', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='satisfaction_responses', verbose_name='سفارش')
    followup = models.OneToOneField(
        FollowUp, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='satisfaction', verbose_name='پیگیری')
    score = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)], verbose_name='نمره (۱ تا ۵)')
    comment = models.TextField(blank=True, verbose_name='نظر مراجع')
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES,
                               default='call', verbose_name='کانال')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='ثبت‌کننده')
    created_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='زمان ثبت')

    class Meta:
        verbose_name = 'نظر رضایت‌سنجی'
        verbose_name_plural = 'نظرهای رضایت‌سنجی'
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.patient_id}: {self.score}/5'

    @property
    def tone(self):
        return 'danger' if self.score <= 2 else 'warning' if self.score == 3 else 'success'
    
# ═════════════════════════════ لینک نظرسنجی ═════════════════════════════

def generate_survey_token():
    return secrets.token_urlsafe(24)


class SurveyInvite(models.Model):
    token = models.CharField(max_length=40, unique=True, db_index=True, default=generate_survey_token)
    patient = models.ForeignKey('reception.Patient', on_delete=models.CASCADE,
                                related_name='survey_invites', verbose_name='بیمار')
    order = models.ForeignKey('reception.Order', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='survey_invites', verbose_name='سفارش')
    followup = models.ForeignKey(FollowUp, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='survey_invites', verbose_name='پیگیری')
    phone = models.CharField(max_length=20, blank=True, verbose_name='شماره ارسال')
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField(verbose_name='انقضا')
    used_at = models.DateTimeField(null=True, blank=True, verbose_name='زمان پاسخ')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='+')

    class Meta:
        verbose_name = 'دعوت نظرسنجی'
        verbose_name_plural = 'دعوت‌های نظرسنجی'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.patient_id} ({self.token[:6]}…)'

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self):
        return self.used_at is None and not self.is_expired