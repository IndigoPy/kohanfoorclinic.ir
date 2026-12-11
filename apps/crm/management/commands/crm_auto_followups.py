# apps/crm/management/commands/crm_auto_followups.py
from django.core.management.base import BaseCommand
from django.db import transaction
from django.test.utils import override_settings

from apps.crm import rules

LABELS = {
    'no_show': 'عدم حضور در نوبت', 'post_exam': 'معاینه بدون سفارش',
    'ready_delivery': 'سفارش آماده تحویل', 'satisfaction': 'رضایت‌سنجی پس از تحویل',
    'payment': 'مانده تسویه‌نشده', 'closed': 'بسته‌شده خودکار',
}


class Command(BaseCommand):
    help = ('اجرای قوانین پیگیری خودکار. امن برای اجرای مکرر (cron). '
            'با --dry-run فقط نشان می‌دهد چه می‌سازد و هیچ‌چیز ذخیره نمی‌کند.')

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--only', nargs='+', choices=[n for n, _ in rules.SCANS])

    def handle(self, *args, **opts):
        dry = opts['dry_run']
        if dry:
            # dry-run حتی با کلید اصلی خاموش کار می‌کند، ولی همه‌چیز rollback می‌شود
            with override_settings(CRM_AUTO_FOLLOWUPS_ENABLED=True):
                with transaction.atomic():
                    result = rules.run_all(only=opts['only'])
                    transaction.set_rollback(True)
        else:
            result = rules.run_all(only=opts['only'])
            if result is None:
                self.stderr.write('CRM_AUTO_FOLLOWUPS_ENABLED خاموش است؛ در settings.py آن را True کنید.')
                return

        for key, n in result.items():
            self.stdout.write(f'{LABELS.get(key, key):28} {n}')
        self.stdout.write(self.style.SUCCESS('پایان' + (' (dry-run؛ چیزی ذخیره نشد)' if dry else '')))
