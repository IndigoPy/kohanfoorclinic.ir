from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('reception', '0021_orderitem_delivery_date_order_item_priority'),
    ]

    operations = [
        migrations.AddField(
            model_name='orderitem',
            name='pricing_breakdown',
            field=models.JSONField(blank=True, default=dict, help_text='Snapshot اجزای قیمت در زمان ثبت یا ویرایش قلم', verbose_name='جزئیات محاسبه قیمت'),
        ),
        migrations.CreateModel(
            name='PriceChangeLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('change_type', models.CharField(choices=[('created', 'ایجاد قیمت'), ('price_changed', 'تغییر قیمت'), ('discount_changed', 'تغییر تخفیف'), ('price_and_discount_changed', 'تغییر قیمت و تخفیف')], max_length=32)),
                ('old_unit_price', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('new_unit_price', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('old_discount', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('new_discount', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('reason', models.TextField(blank=True, default='')),
                ('pricing_breakdown', models.JSONField(blank=True, default=dict)),
                ('changed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='price_change_logs', to=settings.AUTH_USER_MODEL)),
                ('order', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='price_change_logs', to='reception.order')),
                ('order_item', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='price_change_logs', to='reception.orderitem')),
            ],
            options={'ordering': ['-created_at']},
        ),
    ]
