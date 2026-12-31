from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('reception', '0022_orderitem_pricing_breakdown_pricechangelog')]
    operations = [migrations.AddField(
        model_name='orderinvoice', name='pricing_snapshot',
        field=models.JSONField(blank=True, default=dict, verbose_name='Snapshot مالی فاکتور'),
    )]
