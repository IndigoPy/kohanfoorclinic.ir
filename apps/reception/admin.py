from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from .models import *
from .models.orders import PaymentAccount
from .models.patient import *
from .models.services import ServiceDefaultDesign, ServiceFieldOption

from .models.services import ServiceDefaultDesign, ServiceFieldOption


def sync_option_rows(field):
    """برای هر گزینه‌ی دراپ‌داون (یا true برای چک‌باکس) ردیف قیمت با مبلغ ۰ می‌سازد."""
    if field.field_type == 'select':
        opts = [o.strip() for o in (field.dropdown_options or '').split(',') if o.strip()]
    elif field.field_type == 'checkbox':
        opts = ['true']
    else:
        return
    for o in opts:
        ServiceFieldOption.objects.get_or_create(field=field, option=o)


class ServiceDefaultDesignInline(admin.TabularInline):
    model = ServiceDefaultDesign
    extra = 1
    autocomplete_fields = ('design',)


class ServiceDynamicFieldInline(admin.TabularInline):
    model = ServiceDynamicField
    extra = 1
    fields = ('name', 'label', 'field_type', 'dropdown_options', 'default_value', 'is_required')


@admin.register(Services)
class ServicesAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "has_size", "unit_price", "base_cost")
    search_fields = ("name",)
    list_filter = ("category", "has_size")
    inlines = (ServiceDefaultDesignInline, ServiceDynamicFieldInline)

    def save_formset(self, request, form, formset, change):
        super().save_formset(request, form, formset, change)
        if formset.model is ServiceDynamicField:
            for f in ServiceDynamicField.objects.filter(service=form.instance):
                sync_option_rows(f)


class ServiceFieldOptionInline(admin.TabularInline):
    model = ServiceFieldOption
    extra = 0


@admin.register(ServiceDynamicField)
class ServiceDynamicFieldAdmin(admin.ModelAdmin):
    list_display = ('label', 'name', 'service', 'field_type', 'default_value', 'is_required')
    list_filter = ('service', 'field_type', 'is_required')
    search_fields = ('name', 'label', 'service__name')
    autocomplete_fields = ['service']
    inlines = (ServiceFieldOptionInline,)
    fieldsets = (
        ('اطلاعات پایه', {'fields': ('service', 'name', 'label', 'is_required')}),
        ('نوع فیلد و مقادیر', {
            'fields': ('field_type', 'dropdown_options', 'default_value'),
            'description': 'اگر دراپ‌داون است گزینه‌ها را با کاما وارد کنید. مقدار پیش‌فرض باید یکی از گزینه‌ها باشد.',
        }),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        sync_option_rows(form.instance)


@admin.register(ServiceFieldOption)
class ServiceFieldOptionAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'field', 'option', 'mode', 'price',
                    'has_coefficient', 'coefficient_unit')
    list_editable = ('mode', 'price', 'has_coefficient', 'coefficient_unit')
    list_filter = ('field__service', 'field')
    search_fields = ('option', 'field__label', 'field__service__name')

    @admin.display(description='خدمت')
    def service_name(self, o):
        return o.field.service.name


@admin.register(ServiceMeasurements)
class ServiceMeasurementsAdmin(admin.ModelAdmin):
    list_display = ('label', 'name', 'service', 'field_type', 'is_required')
    list_filter = ('service', 'field_type', 'is_required')
    search_fields = ('name', 'label', 'service__name')
    autocomplete_fields = ['service']
    fieldsets = (
        ('اطلاعات پایه', {'fields': ('service', 'name', 'label', 'is_required')}),
        ('نوع فیلد و مقادیر', {'fields': ('field_type', 'dropdown_options')}),
    )
# =============================
# Patient
# =============================

@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "first_name",
        "last_name",
        "phone",
        "national_id",
        "stage",
        "created_at",
    )
    search_fields = (
        "first_name",
        "last_name",
        "phone",
        "national_id",
    )
    list_filter = (
        "stage",
        "created_at",
    )


# =============================
# Services
# =============================

@admin.register(ServicesCategory)
class ServicesCategoryAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(ServiceSubCategory)
class ServiceSubCategoryAdmin(admin.ModelAdmin):
    search_fields = ("name",)
    list_filter = ("category",)


class ServiceDynamicFieldInline(admin.TabularInline):
    model = ServiceDynamicField
    extra = 1
    fields = ('name', 'label', 'field_type', 'dropdown_options', 'is_required', 'default_value','option_prices')


class ServiceDefaultDesignInline(admin.TabularInline):
    model = ServiceDefaultDesign
    extra = 1
    # autocomplete_fields = ('design',)  # در صورت نیاز فعال کنید


@admin.register(ServiceVariant)
class ServiceVariantAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "service",
    )
    search_fields = ("name",)
    list_filter = ("service",)


@admin.register(ServiceSizePrice)
class ServiceSizePriceAdmin(admin.ModelAdmin):
    list_display = (
        "service",
        "variant",
        "foot_length_min",
        "foot_length_max",
        "price",
    )
    list_filter = ("service",)


# =============================
# Design
# =============================

@admin.register(Design)
class DesignAdmin(admin.ModelAdmin):
    list_display = ('name', 'kind', 'priority', 'price', 'has_coefficient',
                    'coefficient_unit', 'cost')
    list_editable = ('priority',)
    list_filter = ('kind', 'has_coefficient', 'categories', 'services')
    search_fields = ('name',)
    ordering = ('priority', 'name')


# =============================
# Examination
# =============================

@admin.register(Observation)
class ObservationAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Exercises)
class ExercisesAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "difficulty",
        "duration_minutes",
    )
    list_filter = ("difficulty",)
    search_fields = ("name",)


@admin.register(Examination)
class ExaminationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "patient",
        "doctor_name",
        "created_at",
    )
    search_fields = (
        "patient__first_name",
        "patient__last_name",
    )
    filter_horizontal = (
        "observations",
        "exercises",
        "prescription_designs",
    )


@admin.register(Measurement)
class MeasurementAdmin(admin.ModelAdmin):
    list_display = (
        "patient",
        "parameter",
        "value",
        "unit",
        "is_size_driver",
    )
    search_fields = ("parameter",)
    list_filter = ("is_size_driver",)


@admin.register(PriceChangeLog)
class PriceChangeLogAdmin(admin.ModelAdmin):
    list_display = (
        'created_at', 'order', 'order_item', 'change_type',
        'old_unit_price', 'new_unit_price', 'old_discount', 'new_discount',
        'changed_by',
    )
    list_filter = ('change_type', 'created_at')
    search_fields = (
        'order__patient__first_name', 'order__patient__last_name',
        'order__patient__phone', 'order_item__service__name',
        'changed_by__username',
    )
    readonly_fields = (
        'created_at', 'updated_at', 'order', 'order_item', 'changed_by',
        'change_type', 'old_unit_price', 'new_unit_price',
        'old_discount', 'new_discount', 'pricing_breakdown', 'reason',
    )


# =============================
# Order Inlines
# =============================

class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 1
    # autocomplete_fields = ("service", "variant")


class OrderItemDesignInline(admin.TabularInline):
    model = OrderItemDesign
    extra = 1
    autocomplete_fields = ("design",)


# =============================
# Orders
# =============================

@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "patient",
        "status",
        "total_price",
        "created_at",
    )
    search_fields = (
        "patient__first_name",
        "patient__last_name",
    )
    list_filter = (
        "status",
        "created_at",
    )
    # autocomplete_fields = (
    #     "patient",
    #     "examination",
    # )
    inlines = (
        OrderItemInline,
        OrderItemDesignInline,
    )


# =============================
# Manufacturing
# =============================

@admin.register(Technician)
class TechnicianAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "specialization",
        "phone",
        "is_active",
    )
    search_fields = ("name",)


@admin.register(PatientScan)
class PatientScanAdmin(admin.ModelAdmin):
    list_display = (
        "patient",
        "scan_type",
        "technician",
        "created_at",
    )
    list_filter = ("scan_type",)
    autocomplete_fields = (
        "patient",
        "order",
        "technician",
    )


@admin.register(ManufacturingStage)
class ManufacturingStageAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "order",
        "is_active",
    )
    ordering = ("order",)


@admin.register(ProductionTracking)
class ProductionTrackingAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "stage",
        "technician",
        "status",
        "started_at",
        "completed_at",
    )
    list_filter = (
        "status",
        "stage",
    )
    # autocomplete_fields = (
    #     "order",
    #     "stage",
    #     "technician",
    # )


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "delivered_at",
        "delivered_by",
    )
    autocomplete_fields = ("order",)


@admin.register(PaymentAccount)
class PaymentAccountAdmin(admin.ModelAdmin):
    list_display = ('name', 'method', 'account_number', 'is_active')
    list_filter = ('method', 'is_active')


@admin.register(UnderlyingDisease)
class DiseaseAdmin(admin.ModelAdmin):
    list_display = ('name',)


@admin.register(OrthoticHistoryType)
class OrthoticAdmin(admin.ModelAdmin):
    list_display = ('name',)


@admin.register(Referrer)
class ReferrerAdmin(admin.ModelAdmin):
    list_display = ('code', 'full_name', 'category', 'workplace', 'phone', 'is_active')
    list_filter = ('category', 'is_active')
    search_fields = ('code', 'full_name', 'phone', 'workplace')
    readonly_fields = ('code',)
