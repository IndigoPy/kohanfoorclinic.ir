from django.core.management.base import BaseCommand

from apps.crm.models import MessageTemplate

DEFAULTS = [
    ('reminder_tomorrow', 'یادآوری نوبت فردا', 'reminder', 10,
     '{name} عزیز، یادآوری می‌شود نوبت شما فردا ساعت {time} در {clinic} ثبت شده است.'),
    ('change_time', 'تغییر ساعت حضور', 'change', 20,
     '{name} عزیز، لطفاً یک ساعت زودتر از زمان مقرر ({time}) در {clinic} حضور یابید.'),
    ('cancel_appointment', 'لغو نوبت', 'cancel', 30,
     '{name} عزیز، نوبت {date} شما به دلیل مشکلات پیش‌بینی‌نشده لغو گردید. '
     'برای دریافت نوبت جدید با کلینیک تماس بگیرید.'),
    ('satisfaction_survey', 'لینک نظرسنجی', 'general', 40,
     '{name} عزیز، از اینکه {clinic} را انتخاب کردید سپاسگزاریم. '
     'لطفاً با چند ثانیه وقت، نظرتان را ثبت کنید: {link}'),
]


class Command(BaseCommand):
    help = 'ساخت قالب‌های پیش‌فرض پیامک (ویرایش‌های موجود را تغییر نمی‌دهد).'

    def handle(self, *args, **opts):
        created = 0
        for key, title, category, order, body in DEFAULTS:
            _, new = MessageTemplate.objects.get_or_create(
                key=key, defaults=dict(title=title, category=category, sort_order=order, body=body))
            created += new
        self.stdout.write(self.style.SUCCESS(f'{created} قالب جدید ساخته شد.'))