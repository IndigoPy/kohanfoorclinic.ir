from decimal import Decimal

import jdatetime
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django_jalali.db import models as jmodels

from apps.reception.models.patient import SoftDeleteModel, TimeStampedModel


class Supplier(TimeStampedModel, SoftDeleteModel):
    name = models.CharField('نام تأمین‌کننده', max_length=200)
    phone = models.CharField('تلفن', max_length=20, blank=True)
    notes = models.TextField('توضیحات', blank=True)

    def __str__(self):
        return self.name


class Material(TimeStampedModel, SoftDeleteModel):
    KIND_CHOICES = (
        ('raw', 'ماده اولیه'),
        ('finished', 'کالای آماده (کفی/قطعه)'),
        ('consumable', 'مصرفی (چسب، ...)'),
    )
    name = models.CharField('نام', max_length=200)
    code = models.CharField('کد', max_length=50, unique=True, null=True, blank=True)
    kind = models.CharField('نوع', max_length=12, choices=KIND_CHOICES, default='raw', db_index=True)
    unit = models.CharField('واحد مصرف', max_length=30,
                            help_text='کوچک‌ترین واحدی که مصرف می‌شود؛ مثلاً: سانتی‌متر مربع، عدد، جفت')
    purchase_unit = models.CharField(
        'واحد خرید', max_length=30, blank=True,
        help_text='مثلاً: متر، رول، کارتن. اگر خالی باشد خرید هم با واحد مصرف است')
    conversion_factor = models.DecimalField(
        'ضریب تبدیل', max_digits=14, decimal_places=4, default=1,
        help_text='هر ۱ واحد خرید = چند واحد مصرف؟ (مثلاً هر متر چرم با عرض ۱۲۰ = ۱۲۰۰۰ سانتی‌متر مربع)')
    min_stock = models.DecimalField('حداقل موجودی (هشدار)', max_digits=14, decimal_places=3, default=0)

    # فقط توسط services.post_movement تغییر می‌کنند
    quantity_on_hand = models.DecimalField(max_digits=14, decimal_places=3, default=0, editable=False)
    avg_cost = models.DecimalField('میانگین بها', max_digits=16, decimal_places=4, default=0, editable=False)
    last_cost = models.DecimalField(max_digits=16, decimal_places=4, default=0, editable=False)

    class Meta:
        ordering = ['kind', 'name']
        verbose_name = 'کالا / ماده'
        verbose_name_plural = 'کالاها و مواد'

    def __str__(self):
        return f'{self.name} ({self.unit})'

    def clean(self):
        if self.purchase_unit and self.conversion_factor <= 0:
            raise ValidationError('ضریب تبدیل باید بزرگ‌تر از صفر باشد.')

    @property
    def buy_unit_label(self):
        return self.purchase_unit or self.unit

    @property
    def on_hand_in_purchase_units(self):
        if not self.purchase_unit or not self.conversion_factor:
            return None
        return self.quantity_on_hand / self.conversion_factor

    @property
    def stock_value(self):
        return max(self.quantity_on_hand, Decimal('0')) * self.avg_cost

    @property
    def is_low(self):
        return self.min_stock > 0 and self.quantity_on_hand <= self.min_stock


class StockMovement(models.Model):
    """دفتر حرکت انبار؛ فقط‌افزودنی. quantity با علامت: ورودی +، خروجی −."""
    PURCHASE, CONSUMPTION, WASTE = 'purchase', 'consumption', 'waste'
    ADJUSTMENT, OPENING, SUPPLIER_RETURN = 'adjustment', 'opening', 'supplier_return'
    TYPE_CHOICES = (
        (PURCHASE, 'خرید'), (CONSUMPTION, 'مصرف در سفارش'), (WASTE, 'ضایعات'),
        (ADJUSTMENT, 'اصلاح شمارش'), (OPENING, 'موجودی اول دوره'),
        (SUPPLIER_RETURN, 'برگشت به تأمین‌کننده'),
    )

    material = models.ForeignKey(Material, on_delete=models.PROTECT, related_name='movements')
    movement_type = models.CharField(max_length=20, choices=TYPE_CHOICES, db_index=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=16, decimal_places=4, default=0)
    total_cost = models.DecimalField(max_digits=16, decimal_places=2, default=0)   # با علامت
    balance_after = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)

    order_item = models.ForeignKey('reception.OrderItem', null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='stock_movements')
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL)
    document_no = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-occurred_at', '-id']
        indexes = [models.Index(fields=['material', '-occurred_at']),
                   models.Index(fields=['movement_type', 'occurred_at'])]


class PurchaseReceipt(TimeStampedModel):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, verbose_name='تأمین‌کننده')
    date = jmodels.jDateField('تاریخ خرید', default=jdatetime.date.today)
    invoice_no = models.CharField('شماره فاکتور', max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)
    is_posted = models.BooleanField('ثبت در انبار شد', default=False, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-id']
        verbose_name = 'خرید / ورود به انبار'
        verbose_name_plural = 'خریدها / ورود به انبار'

    @property
    def total(self):
        return sum((l.quantity * l.unit_price for l in self.lines.all()), Decimal('0'))

    def __str__(self):
        return f'خرید #{self.pk} — {self.supplier}'


class PurchaseLine(models.Model):
    receipt = models.ForeignKey(PurchaseReceipt, on_delete=models.CASCADE, related_name='lines')
    material = models.ForeignKey(Material, on_delete=models.PROTECT, verbose_name='کالا')
    quantity = models.DecimalField('مقدار (به واحد خرید)', max_digits=14, decimal_places=3)
    unit_price = models.DecimalField('قیمت هر واحد خرید (تومان)', max_digits=14, decimal_places=2)
    factor_used = models.DecimalField(max_digits=14, decimal_places=4, default=1, editable=False)
    movement = models.OneToOneField(StockMovement, null=True, blank=True, editable=False,
                                    on_delete=models.SET_NULL, related_name='+')


class ServiceMaterialUsage(models.Model):
    """دستور ساخت: مصرف تخمینی به‌ازای هر واحد قلم."""
    service = models.ForeignKey('reception.Services', on_delete=models.CASCADE,
                                related_name='material_usages', verbose_name='خدمت')
    option = models.ForeignKey('reception.ServiceFieldOption', null=True, blank=True,
                               on_delete=models.CASCADE, verbose_name='فقط وقتی این گزینه انتخاب شد',
                               help_text='مثلاً «نوع روکش: چرم». خالی = همیشه')
    design = models.ForeignKey('reception.Design', null=True, blank=True,
                               on_delete=models.CASCADE, verbose_name='فقط وقتی این طراحی انتخاب شد')
    material = models.ForeignKey(Material, on_delete=models.PROTECT, verbose_name='ماده')
    quantity = models.DecimalField('مقدار به‌ازای هر واحد', max_digits=12, decimal_places=3,
                                   null=True, blank=True)
    multiply_by_coefficient = models.BooleanField(
        'در ضریب درمانگر ضرب شود', default=False,
        help_text='مثلاً ودج: هر سانتی‌متر ضریب = ۲ گرم فوم')
    scale_by_size = models.BooleanField(
        'بر اساس طول پا (جدول بازه)', default=False,
        help_text='اگر فعال باشد مقدار از جدول سایز خوانده می‌شود و فیلد «مقدار» نادیده گرفته می‌شود')
    factor = models.DecimalField(
        'ضریب مصرف', max_digits=6, decimal_places=3, default=1,
        help_text='مثلاً ضخامت بیشتر = ۱٫۱۵ ، صندل (روکش دور) = ۱٫۸ ، ضایعات رول = ۱٫۱۵')

    def clean(self):
        if self.option_id and self.design_id:
            raise ValidationError('گزینه و طراحی را هم‌زمان انتخاب نکن.')
        if not self.scale_by_size and not self.quantity:
            raise ValidationError('مقدار را وارد کن یا «بر اساس طول پا» را فعال کن.')


class MaterialAreaRule(models.Model):
    """مصرف تخمینی ماده بر اساس بازه‌ی طول پا (برای هر پا)."""
    usage = models.ForeignKey(ServiceMaterialUsage, on_delete=models.CASCADE, related_name='size_rules')
    foot_length_min = models.DecimalField('حداقل طول پا (سانتی‌متر)', max_digits=5, decimal_places=1)
    foot_length_max = models.DecimalField('حداکثر طول پا (سانتی‌متر)', max_digits=5, decimal_places=1)
    quantity_per_foot = models.DecimalField('مصرف برای هر پا', max_digits=12, decimal_places=3)

    class Meta:
        ordering = ['foot_length_min']

    def clean(self):
        if self.foot_length_max <= self.foot_length_min:
            raise ValidationError('حداکثر باید از حداقل بزرگ‌تر باشد.')


class OrderItemMaterial(models.Model):
    """مصرف یک قلم سفارش: تخمین از BOM یا ثبت دستی کارگاه؛ با «آماده تحویل» از انبار کم می‌شود."""
    order_item = models.ForeignKey('reception.OrderItem', on_delete=models.CASCADE, related_name='materials')
    material = models.ForeignKey(Material, on_delete=models.PROTECT)
    planned_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    actual_qty = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    source = models.CharField(max_length=10, default='manual', choices=(('bom', 'BOM'), ('manual', 'دستی')))
    movement = models.OneToOneField(StockMovement, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='item_line')
    unit_cost = models.DecimalField(max_digits=16, decimal_places=4, default=0)
    total_cost = models.DecimalField(max_digits=16, decimal_places=2, default=0)   # مثبت

    @property
    def final_qty(self):
        return self.actual_qty if self.actual_qty is not None else self.planned_qty