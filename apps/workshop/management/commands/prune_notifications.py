from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.reception.models import Notification


class Command(BaseCommand):
    help = 'حذف اعلان‌های خوانده‌شده‌ی قدیمی.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=60)

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=options['days'])
        deleted, _ = Notification.objects.filter(
            is_read=True, created_at__lt=cutoff).delete()
        self.stdout.write(self.style.SUCCESS(f'{deleted} اعلان حذف شد.'))