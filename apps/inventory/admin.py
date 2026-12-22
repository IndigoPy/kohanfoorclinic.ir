from django.contrib import admin

from . import services
from .models import (Material, MaterialAreaRule, PurchaseLine, PurchaseReceipt,
                     ServiceMaterialUsage, StockMovement, Supplier)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'is_active')
    search_fields = ('name',)


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'kind', 'unit', 'purchase_unit', 'conversion_factor',
                    'quantity_on_hand', 'avg_cost', 'min_stock', 'is_active')
    list_filter = ('kind', 'is_active')
    search_fields = ('name', 'code')
    readonly_fields = ('quantity_on_hand', 'avg_cost', 'last_cost')


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ('occurred_at', 'material', 'movement_type', 'quantity', 'unit_cost',
                    'total_cost', 'balance_after', 'order_item', 'created_by')
    list_filter = ('movement_type', 'material')
    search_fields = ('material__name', 'note', 'document_no')
    date_hierarchy = 'occurred_at'

    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


class PurchaseLineInline(admin.TabularInline):
    model = PurchaseLine
    extra = 3
    autocomplete_fields = ('material',)
    fields = ('material', 'quantity', 'buy_unit', 'unit_price')

    @admin.display(description='واحد خرید')
    def buy_unit(self, obj):
        return obj.material.buy_unit_label if obj.pk else '—'

    def get_readonly_fields(self, request, obj=None):
        base = ('buy_unit',)
        return base + (('material', 'quantity', 'unit_price') if obj and obj.is_posted else ())

    def has_add_permission(self, request, obj=None):
        return not (obj and obj.is_posted)

    def has_delete_permission(self, request, obj=None):
        return not (obj and obj.is_posted)


@admin.register(PurchaseReceipt)
class PurchaseReceiptAdmin(admin.ModelAdmin):
    list_display = ('id', 'supplier', 'date', 'invoice_no', 'is_posted')
    list_filter = ('supplier', 'is_posted')
    inlines = (PurchaseLineInline,)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        services.post_receipt(form.instance, request.user)


class MaterialAreaRuleInline(admin.TabularInline):
    model = MaterialAreaRule
    extra = 3


@admin.register(ServiceMaterialUsage)
class ServiceMaterialUsageAdmin(admin.ModelAdmin):
    list_display = ('service', 'option', 'design', 'material', 'quantity',
                    'scale_by_size', 'factor', 'multiply_by_coefficient')
    list_filter = ('service',)
    autocomplete_fields = ('material', 'option', 'design')
    inlines = (MaterialAreaRuleInline,)