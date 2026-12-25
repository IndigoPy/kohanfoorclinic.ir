from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'

    def ready(self):
        from auditlog.registry import auditlog
        from django.apps import apps
        from django.contrib.auth.models import User

        for label in (
            'reception.Patient', 'reception.Examination', 'reception.Document',
            'reception.Order', 'reception.OrderItem', 'reception.Payment',
            'reception.VisitFee', 'reception.OrderInvoice', 'reception.Services',
            'reception.Design', 'reception.ServiceSizePrice',
            'reception.ServiceFieldOption', 'appointments.Appointment',
            'inventory.Material',
        ):
            auditlog.register(apps.get_model(label))

        auditlog.register(User, exclude_fields=['last_login'],
                          mask_fields=['password'], m2m_fields={'groups'})