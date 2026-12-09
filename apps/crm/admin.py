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
