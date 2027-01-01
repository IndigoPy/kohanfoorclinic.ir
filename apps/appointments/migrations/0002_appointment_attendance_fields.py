from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('appointments', '0001_initial'),
    ]
    operations = [
        migrations.AddField(model_name='appointment', name='checked_in_at', field=models.DateTimeField(blank=True, null=True, verbose_name='زمان ورود بیمار')),
        migrations.AddField(model_name='appointment', name='completed_at', field=models.DateTimeField(blank=True, null=True, verbose_name='زمان پایان مراجعه')),
        migrations.AddField(model_name='appointment', name='checked_in_by', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='checked_in_appointments', to=settings.AUTH_USER_MODEL, verbose_name='پذیرش‌کننده')),
    ]
