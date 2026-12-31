from django.core.management.base import BaseCommand
from apps.personnel.routines import sync


class Command(BaseCommand):
    help = 'همگام‌سازی وظایف روزانه و صف سفارش‌ها و پیگیری‌ها'

    def handle(self, *args, **options):
        self.stdout.write(f'{sync()} وظیفه جدید')
