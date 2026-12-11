from django.contrib import admin

from .models import PatientEvent


@admin.register(PatientEvent)
class PatientEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'patient', 'event_type', 'title', 'source', 'occurred_at', 'created_by')
    list_filter = ('category', 'source', 'needs_review', 'event_type')
    search_fields = ('patient__first_name', 'patient__last_name', 'patient__case_number',
                     'title', 'description', 'contact_phone')
    date_hierarchy = 'occurred_at'
    raw_id_fields = ('patient', 'appointment', 'order', 'created_by')
    readonly_fields = ('created_at', 'dedupe_key')


from .models import FollowUp  # noqa: E402


@admin.register(FollowUp)
class FollowUpAdmin(admin.ModelAdmin):
    list_display = ('id', 'patient', 'reason', 'due_date', 'status', 'assigned_to', 'source')
    list_filter = ('status', 'reason', 'source', 'priority')
    search_fields = ('patient__first_name', 'patient__last_name', 'patient__case_number',
                     'contact_name', 'contact_phone', 'description')
    raw_id_fields = ('patient', 'appointment', 'order', 'assigned_to', 'created_by', 'completed_by')
    readonly_fields = ('created_at', 'auto_key')
    
from django import forms  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402

from .messaging import VARIABLES, used_variables  # noqa: E402
from .models import MessageTemplate  # noqa: E402


class MessageTemplateForm(forms.ModelForm):
    class Meta:
        model = MessageTemplate
        fields = '__all__'
        widgets = {'body': forms.Textarea(attrs={'rows': 5})}

    def clean_body(self):
        body = self.cleaned_data['body']
        unknown = used_variables(body) - set(VARIABLES)
        if unknown:
            raise ValidationError(
                'متغیر نامعتبر: ' + '، '.join('{%s}' % u for u in sorted(unknown)) +
                ' — مجاز: ' + '، '.join('{%s}' % v for v in VARIABLES))
        return body


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    form = MessageTemplateForm
    list_display = ('title', 'key', 'category', 'is_active', 'sort_order', 'updated_at')
    list_editable = ('is_active', 'sort_order')
    list_filter = ('category', 'is_active')
    search_fields = ('title', 'key', 'body')
    
from .models import PatientTag  # noqa: E402


@admin.register(PatientTag)
class PatientTagAdmin(admin.ModelAdmin):
    list_display = ('name', 'color', 'is_active', 'sort_order', 'usage')
    list_editable = ('is_active', 'sort_order')
    search_fields = ('name',)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields['color'].widget = forms.TextInput(attrs={'type': 'color'})
        return form

    @admin.display(description='تعداد استفاده')
    def usage(self, obj):
        return obj.assignments.count()
    
from .models import SatisfactionResponse  # noqa: E402


@admin.register(SatisfactionResponse)
class SatisfactionResponseAdmin(admin.ModelAdmin):
    list_display = ('id', 'patient', 'score', 'channel', 'created_by', 'created_at')
    list_filter = ('score', 'channel')
    search_fields = ('patient__first_name', 'patient__last_name', 'patient__case_number', 'comment')
    raw_id_fields = ('patient', 'order', 'followup', 'created_by')
