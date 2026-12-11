from datetime import timedelta

import jdatetime
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.calls.services import queue_sms_commands
from apps.crm.messaging import render_for_appointment
from apps.crm.models import MessageTemplate
from apps.crm.phones import normalize_phone
from apps.crm.services import log_event


class Command(BaseCommand):
    help = ('صف‌کردن پیامک یادآوری برای نوبت‌های روز بعد. هر نوبت فقط یک بار '
            '(با پرچم reminder_sms_sent). برای cron امن است.')

    def add_arguments(self, parser):
        parser.add_argument('--days-ahead', type=int, default=1)
        parser.add_argument('--template', default='reminder_tomorrow')
        parser.add_argument('--include-confirmed', action='store_true',
                            help='وضعیت «تایید شده» هم شامل شود (پیش‌فرض: فقط «رزرو شده»)')
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        tpl = MessageTemplate.objects.filter(key=opts['template'], is_active=True).first()
        if tpl is None:
            raise CommandError(f'قالب فعالی با کلید «{opts["template"]}» پیدا نشد '
                               '(seed_message_templates را اجرا کنید).')

        target = timezone.localdate() + timedelta(days=opts['days_ahead'])
        jtarget = jdatetime.date.fromgregorian(date=target)
        statuses = ['scheduled'] + (['confirmed'] if opts['include_confirmed'] else [])
        dry = opts['dry_run']

        qs = (Appointment.objects.filter(date=jtarget, status__in=statuses)
              .select_related('patient').order_by('start_time'))
        sent = skipped = 0

        for appt in qs:
            extra = appt.extra_data if isinstance(appt.extra_data, dict) else {}
            if extra.get('reminder_sms_sent'):
                continue
            phone = (appt.display_phone_1 or '').strip()
            if len(normalize_phone(phone)) < 10:
                skipped += 1
                continue

            body = render_for_appointment(tpl.body, appt)
            if dry:
                self.stdout.write(f'{phone}: {body}')
                sent += 1
                continue

            with transaction.atomic():
                # update() عمداً: سیگنال AppointmentLog نباید این را «علامت‌گذاری دستی» ثبت کند
                Appointment.objects.filter(pk=appt.pk).update(
                    extra_data={**extra, 'reminder_sms_sent': True})
                queue_sms_commands([phone], body)
                log_event(
                    event_type='sms_out', patient=appt.patient, appointment=appt,
                    title='پیامک یادآوری نوبت (خودکار)', description=f'به: {phone}\n{body}',
                    use_current_user=False,
                    dedupe_key=f'reminder:{appt.pk}:{target.isoformat()}',
                    data={'phones': [phone], 'auto': True, 'template': tpl.key})
            sent += 1

        self.stdout.write(self.style.SUCCESS(
            f'{sent} پیامک ' + ('نمایش داده شد (dry-run)' if dry else 'در صف قرار گرفت') +
            f'، {skipped} نوبت بدون شماره معتبر رد شد.'))