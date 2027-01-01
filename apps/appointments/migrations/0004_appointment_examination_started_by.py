from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL), ('appointments', '0003_appointment_examination_started_at')]
    operations = [migrations.AddField(model_name='appointment', name='examination_started_by', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='started_examinations', to=settings.AUTH_USER_MODEL, verbose_name='معاینه‌گر'))]
