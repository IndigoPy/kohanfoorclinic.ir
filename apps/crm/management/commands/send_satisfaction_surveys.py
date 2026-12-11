from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.crm import surveys
from apps.crm.followups import FollowUpError
from apps.crm.models import FollowUp


class Command(BaseCommand):
    help = ('ارسال پیامک لینک نظرسنجی برای پیگیری‌های «رضایت‌سنجی» سررسیدشده که هنوز '
            'لینکی برایشان فرستاده نشده. برای cron امن است.')

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=30, help='سقف ارسال در هر اجرا')
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        qs = (FollowUp.objects
              .filter(reason='satisfaction', status=FollowUp.STATUS_OPEN,
                      due_date__lte=timezone.localdate(),
                      patient__isnull=False, survey_invites__isnull=True)
              .select_related('patient', 'order').order_by('due_date', 'id')[:opts['limit']])
        sent = skipped = 0
        for fu in qs:
            if opts['dry_run']:
                self.stdout.write(f'{fu.patient.full_name}: {fu.patient.phone}')
                sent += 1
                continue
            try:
                surveys.send_invite(fu)
                sent += 1
            except FollowUpError as exc:
                skipped += 1
                self.stderr.write(f'رد شد ({fu.patient.full_name}): {exc}')
        self.stdout.write(self.style.SUCCESS(
            f'{sent} پیامک ' + ('نمایش داده شد (dry-run)' if opts['dry_run'] else 'در صف قرار گرفت')
            + f'، {skipped} مورد رد شد.'))