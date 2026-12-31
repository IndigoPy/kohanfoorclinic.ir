# reception/models/services.py
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Index, UniqueConstraint

from ..utils import normalize_digits
from .patient import SoftDeleteModel, TimeStampedModel

# =============================
# Service Categories
# =============================


class ServicesCategory(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.name


class ServiceSubCategory(TimeStampedModel, SoftDeleteModel):
    category = models.ForeignKey(
        ServicesCategory, on_delete=models.CASCADE, related_name="subcategories")
    name = models.CharField(max_length=200)

    def __str__(self):
        return f"{self.category.name} - {self.name}"


# =============================
# Services
# =============================

class Services(TimeStampedModel, SoftDeleteModel):
    category = models.ForeignKey(
        ServicesCategory, on_delete=models.PROTECT, related_name="services")
    subcategory = models.ForeignKey(
        ServiceSubCategory, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="services")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    has_size = models.BooleanField(
        default=False, help_text="If true, price is determined by size table")
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    base_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def __str__(self):
        return self.name


# =============================
# Service Variant
# =============================

class ServiceVariant(TimeStampedModel, SoftDeleteModel):
    service = models.ForeignKey(Services, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    def __str__(self):
        return f"{self.service.name} - {self.name}"

    class Meta:
        constraints = [
            UniqueConstraint(fields=["service", "name"], name="unique_variant_per_service")
        ]


# =============================
# Size Based Pricing
# =============================

class ServiceSizePrice(TimeStampedModel):
    service = models.ForeignKey(Services, on_delete=models.CASCADE, related_name="size_prices")
    variant = models.ForeignKey(
        ServiceVariant, on_delete=models.CASCADE, null=True, blank=True,
        related_name="size_prices")
    foot_length_min = models.DecimalField(max_digits=5, decimal_places=2)
    foot_length_max = models.DecimalField(max_digits=5, decimal_places=2)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        indexes = [Index(fields=["service"])]

    def clean(self):
        overlapping = ServiceSizePrice.objects.filter(
            service=self.service, variant=self.variant,
            foot_length_min__lt=self.foot_length_max,
            foot_length_max__gt=self.foot_length_min,
        ).exclude(id=self.id)
        if overlapping.exists():
            raise ValidationError("Size price ranges overlap.")

    def __str__(self):
        return f"{self.service} ({self.foot_length_min}-{self.foot_length_max})"

    @classmethod
    def find_price(cls, service, foot_length, variant=None):
        qs = cls.objects.filter(service=service)
        # A missing variant means the service-level price table. Do not let a
        # row belonging to another variant become an accidental fallback.
        qs = qs.filter(variant=variant)
        return qs.filter(
            foot_length_min__lte=foot_length,
            foot_length_max__gte=foot_length,
        ).first()


# =============================
# Design Options
# =============================

class Design(TimeStampedModel, SoftDeleteModel):
    KIND_CHOICES = (('design', 'طراحی'), ('cover', 'روکش'))

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.PositiveIntegerField(
        default=100, verbose_name="اولویت نمایش",
        help_text="عدد کمتر یعنی نمایش بالاتر در لیست")
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='design', db_index=True)
    has_coefficient = models.BooleanField(
        default=False, verbose_name="ضریب دارد؟",
        help_text="اگر فعال باشد، قیمت نهایی = قیمت واحد × ضریبی که درمانگر تعیین می‌کند")
    coefficient_unit = models.CharField(
        max_length=30, blank=True, verbose_name="واحد ضریب",
        help_text="مثلاً: سانتی‌متر، عدد، میلی‌متر")
    default_coefficient = models.DecimalField(max_digits=6, decimal_places=2, default=1)

    categories = models.ManyToManyField(ServicesCategory, blank=True, related_name="designs")
    services = models.ManyToManyField(Services, blank=True, related_name="designs")

    def __str__(self):
        return self.name

    def line(self, coefficient=None):
        """→ (قیمت واحد، ضریب، قیمت نهایی هر واحد قلم)"""
        coef = Decimal('1')
        if self.has_coefficient:
            try:
                coef = Decimal(str(coefficient)) if coefficient not in (None, '') else self.default_coefficient
            except InvalidOperation:
                coef = self.default_coefficient
            if coef <= 0:
                coef = self.default_coefficient
        return self.price, coef, (self.price * coef).quantize(Decimal('1'))


class ServiceDefaultDesign(models.Model):
    """طراحی‌هایی که هنگام افزودن این خدمت در معاینه، پیش‌فرض تیک می‌خورند."""
    SIDE_CHOICES = (('', 'هر دو پا'), ('left', 'چپ'), ('right', 'راست'))

    service = models.ForeignKey(Services, on_delete=models.CASCADE, related_name='default_designs')
    design = models.ForeignKey(Design, on_delete=models.CASCADE, related_name='+')
    side = models.CharField(max_length=10, blank=True, default='', choices=SIDE_CHOICES)
    coefficient = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        unique_together = ('service', 'design', 'side')


# =============================
# Dynamic Fields for Services
# =============================

class ServiceDynamicField(TimeStampedModel):
    FIELD_TYPES = (
        ('text', 'متن کوتاه'),
        ('number', 'عدد'),
        ('checkbox', 'چک‌باکس (بله/خیر)'),
        ('textarea', 'متن طولانی (توضیحات)'),
        ('select', 'دراپ‌داون (لیست کشویی)'),
    )

    service = models.ForeignKey(Services, on_delete=models.CASCADE, related_name="dynamic_fields")
    name = models.CharField(
        max_length=50, help_text="نام انگلیسی فیلد برای دیتابیس (مثلاً material_type)")
    label = models.CharField(
        max_length=100, help_text="نام نمایشی برای کاربر (مثلاً نوع متریال)")
    field_type = models.CharField(max_length=20, choices=FIELD_TYPES, default='text')
    dropdown_options = models.TextField(
        blank=True, null=True, verbose_name="گزینه‌های دراپ‌داون",
        help_text="فقط برای نوع دراپ‌داون: گزینه‌ها را با ویرگول انگلیسی (,) از هم جدا کنید. مثلاً: چرم,فوم,پلاستیک")
    is_required = models.BooleanField(default=False, verbose_name="اجباری است؟")
    default_value = models.CharField(max_length=200, blank=True, verbose_name="مقدار پیش‌فرض")

    def __str__(self):
        return f"{self.service.name} - {self.label}"


# =============================
# Service Measurments
# =============================
class ServiceMeasurements(TimeStampedModel):
    FIELD_TYPES = (
        ('number', 'عدد'),
        ('checkbox', 'چک‌باکس (بله/خیر)'),
        ('textarea', 'متن طولانی (توضیحات)'),
        ('select', 'دراپ‌داون (لیست کشویی)'),
    )

    service = models.ForeignKey(Services, on_delete=models.CASCADE, related_name="measurements")
    name = models.CharField(max_length=50, help_text="نام انگلیسی فیلد برای دیتابیس (مثلاً foot_length)")
    label = models.CharField(max_length=100, help_text="نام نمایشی برای کاربر (مثلاً طول پا)")
    field_type = models.CharField(max_length=20, choices=FIELD_TYPES, default='number')
    dropdown_options = models.TextField(blank=True, null=True, verbose_name="گزینه‌های دراپ‌داون")
    is_required = models.BooleanField(default=False, verbose_name="اجباری است؟")

    def __str__(self):
        return f"{self.service.name} - {self.label}"


# =============================
# قیمت گزینه‌های فیلد دینامیک
# =============================

class ServiceFieldOption(models.Model):
    MODE_CHOICES = (
        ('add', 'افزودن به قیمت'),
        ('replace', 'جایگزین قیمت پایه'),
        ('per_unit', 'قیمت به‌ازای هر واحد مقدار (فیلد عددی)'),
    )

    field = models.ForeignKey(
        ServiceDynamicField, on_delete=models.CASCADE, related_name='option_prices')
    option = models.CharField(
        max_length=200, verbose_name="گزینه",
        help_text="دقیقاً مثل یکی از گزینه‌های دراپ‌داون. چک‌باکس: true . حالت «به‌ازای واحد»: *")
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='add')
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    has_coefficient = models.BooleanField(default=False, verbose_name="ضریب دارد؟")
    coefficient_unit = models.CharField(max_length=30, blank=True)
    default_coefficient = models.DecimalField(max_digits=6, decimal_places=2, default=1)

    class Meta:
        unique_together = ('field', 'option')

    def __str__(self):
        return f'{self.field.label}: {self.option}'


_TRUE = (True, 'true', 'True', 'on', '1', 1)


def _to_decimal(v):
    try:
        return Decimal(normalize_digits(v).replace('٫', '.').replace(',', '').strip())
    except (InvalidOperation, AttributeError, TypeError):
        return None


def compute_item_price(service, dynamic_fields=None, foot_length=None, variant=None):
    """قیمت یک واحد قلم (بدون طراحی و تخفیف)."""
    dyn = dynamic_fields or {}
    base, cost, source = None, service.base_cost or Decimal('0'), 'unit'

    if service.has_size and foot_length:
        sp = ServiceSizePrice.find_price(service, foot_length, variant)
        if sp:
            base, cost, source = sp.price, sp.cost, 'size'
    if base is None:
        base = service.unit_price or Decimal('0')

    replaced, extras, extra_cost = False, [], Decimal('0')
    rows = ServiceFieldOption.objects.filter(field__service=service).select_related('field')
    for r in rows:
        raw = dyn.get(r.field.name)

        # قیمت به‌ازای هر واحد مقدار (فیلد عددی)
        if r.mode == 'per_unit':
            qty = _to_decimal(raw)
            if qty is None or qty <= 0:
                continue
            amount = (r.price * qty).quantize(Decimal('1'))
            extras.append({'label': f'{r.field.label} ×{qty.normalize():f}', 'amount': amount})
            extra_cost += r.cost * qty
            continue

        if r.field.field_type == 'checkbox':
            hit = raw in _TRUE and r.option == 'true'
        else:
            hit = raw not in (None, '') and str(raw).strip() == r.option.strip()
        if not hit:
            continue

        coef = Decimal('1')
        if r.has_coefficient:
            coef = _to_decimal(dyn.get(f'{r.field.name}__coef')) or r.default_coefficient
            if coef <= 0:
                coef = r.default_coefficient

        amount = (r.price * coef).quantize(Decimal('1'))
        if r.mode == 'replace':
            base, cost, source, replaced = amount, r.cost * coef, 'option', True
        else:
            label = r.field.label if r.field.field_type == 'checkbox' else f'{r.field.label}: {r.option}'
            extras.append({'label': label, 'amount': amount})
            extra_cost += r.cost * coef

    return {
        'base': base, 'extras': extras, 'replaced': replaced, 'source': source,
        'unit_price': base + sum((e['amount'] for e in extras), Decimal('0')),
        'cost': cost + extra_cost,
    }
