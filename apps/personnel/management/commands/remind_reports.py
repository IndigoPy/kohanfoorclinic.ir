"""یادآوری گزارش ثبت‌نشده امروز؛ با cron در پایان شیفت اجرا شود."""
from apps.personnel.roles import staff_users
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.notifications import notify_users
from apps.personnel.models import DailyReport, Shift, StaffRequest


class Command(BaseCommand):
    def handle(self, *args, **options):
        today = timezone.localdate()
        sent = DailyReport.objects.filter(date=today).exclude(status='draft').values('user_id')
        users = staff_users().filter(is_active=True).exclude(pk__in=sent)
        shifts = Shift.objects.filter(date=today)
        leave = StaffRequest.objects.filter(date=today, kind='leave', status='approved')
        users = users.exclude(pk__in=leave.values('user_id'))
        if today.weekday() == 4:
            users = users.filter(pk__in=shifts.exclude(start=None).values('user_id'))
        else:
            users = users.exclude(pk__in=shifts.filter(start=None).values('user_id'))
        notify_users(list(users), title='گزارش امروز ثبت نشده', message='قبل از پایان شیفت ارسال کنید.',
                     url='/personnel/report/', level='warning', dedupe_today=True)
        self.stdout.write(f'{users.count()} یادآوری')
