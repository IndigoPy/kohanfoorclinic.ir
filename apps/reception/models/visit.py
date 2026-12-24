from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from .patient import TimeStampedModel, Patient
from .examination import Examination
from .orders import PaymentMethod, PaymentAccount


class VisitFee(TimeStampedModel):
    STATUS_UNPAID = 'unpaid'
    STATUS_PAID = 'paid'
    STATUS_WAIVED = 'waived'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = (
        (STATUS_UNPAID, 'پرداخت نشده'),
        (STATUS_PAID, 'پرداخت شده'),
        (STATUS_WAIVED, 'معاف'),
        (STATUS_CANCELLED, 'لغو شده'),
    )
    REASON_CHOICES = (
        ('initial', 'اولین مراجعه'),
        ('renewal', 'مراجعه مجدد (تمدید)'),
        ('other', 'سایر'),
    )

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name='visit_fees')
    examination = models.ForeignKey(Examination, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='visit_fees')
    reason = models.CharField(max_length=10, choices=REASON_CHOICES, default='initial')
    amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_UNPAID, db_index=True)

    method = models.CharField(max_length=20, choices=PaymentMethod.choices, blank=True)
    account = models.ForeignKey(PaymentAccount, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='visit_fees')
    reference_number = models.CharField(max_length=100, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True, db_index=True)
    received_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='received_visit_fees')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='created_visit_fees')
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['patient', 'status'])]

    def __str__(self):
        return f'حق ویزیت {self.patient} - {self.get_status_display()}'

    @property
    def formatted_amount(self):
        return '{:,}'.format(int(self.amount))

    @staticmethod
    def validity_days():
        return int(getattr(settings, 'VISIT_FEE_VALIDITY_DAYS', 365))

    def save(self, *args, **kwargs):
        if self.status in (self.STATUS_PAID, self.STATUS_WAIVED):
            self.paid_at = self.paid_at or timezone.now()
            if not self.valid_until:
                self.valid_until = (timezone.localtime(self.paid_at).date()
                                    + timedelta(days=self.validity_days()))
        super().save(*args, **kwargs)

    @classmethod
    def status_for(cls, patient):
        """-> ('valid'|'unpaid'|'expired'|'none', fee|None)"""
        today = timezone.localdate()
        fees = cls.objects.filter(patient=patient).exclude(status=cls.STATUS_CANCELLED)
        done = fees.filter(status__in=(cls.STATUS_PAID, cls.STATUS_WAIVED))

        valid = done.filter(valid_until__gte=today).order_by('-valid_until').first()
        if valid:
            return 'valid', valid
        pending = fees.filter(status=cls.STATUS_UNPAID).first()
        if pending:
            return 'unpaid', pending
        last = done.order_by('-valid_until').first()
        return ('expired', last) if last else ('none', None)

    @classmethod
    def suggested_reason(cls, patient):
        return 'renewal' if cls.objects.filter(
            patient=patient, status__in=(cls.STATUS_PAID, cls.STATUS_WAIVED)).exists() else 'initial'
        
class PrintSettings(models.Model):
    """تنظیمات رسید حرارتی (فقط یک ردیف)."""
    logo = models.ImageField('لوگو', upload_to='print/', blank=True, null=True)
    logo_width = models.PositiveSmallIntegerField('عرض لوگو (میلی‌متر)', default=28)
    receipt_header = models.TextField(
        'سربرگ رسید', blank=True, default='کلینیک سلامت پا کهن',
        help_text='هر خط جدا چاپ می‌شود؛ خط اول درشت‌تر است.')
    receipt_footer = models.TextField(
        'پانویس رسید', blank=True, default='از اعتماد شما سپاسگزاریم\nkohanfootclinic.ir')

    class Meta:
        verbose_name = 'تنظیمات چاپ'
        verbose_name_plural = 'تنظیمات چاپ'

    def __str__(self):
        return 'تنظیمات چاپ'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]
