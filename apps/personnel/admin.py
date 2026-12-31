from django.contrib import admin
from django.forms import BaseInlineFormSet

from .charges import validate_rules
from .models import Charge, PayrollRule


class ChargeSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        rows = [f.instance for f in self.forms if f.cleaned_data and not f.cleaned_data.get('DELETE')]
        validate_rules(self.instance, rows)


class ChargeInline(admin.TabularInline):
    model = Charge
    formset = ChargeSet
    extra = 1


@admin.register(PayrollRule)
class PayrollRuleAdmin(admin.ModelAdmin):
    list_display = ('year','month','source','enabled','updated_at')
    list_filter = ('year','enabled')
    inlines = [ChargeInline]
    save_as = True
    fieldsets = [(None, {
        'fields': (('year','month'), 'source', 'enabled', 'exemption',
                   ('insurance_floor','insurance_cap'), 'deductible'),
        'description': 'آخرین نسخه فعال از ماه شروع تا نسخه بعدی در همان سال اعمال می‌شود. '
                       'مبالغ ماهانه به تومان و نرخ‌ها درصد هستند. پله اول مالیات از صفر پس از معافیت شروع می‌شود. '
                       'سهم کارفرما از حقوق کم نمی‌شود. برای تغییر دوره از ذخیره به عنوان جدید استفاده کنید.'
    })]
