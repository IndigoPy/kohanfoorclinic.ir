from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('appointments', '0002_appointment_attendance_fields')]
    operations = [migrations.AddField(
        model_name='appointment', name='examination_started_at',
        field=models.DateTimeField(blank=True, null=True, verbose_name='زمان شروع معاینه'),
    )]
