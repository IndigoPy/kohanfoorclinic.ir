# apps/crm/management/commands/backfill_crm_events.py
from datetime import datetime, time

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.appointments.models.appointment import AppointmentLog
from apps.calls.models import CallLog, SmsLog
from apps.crm import builders
from apps.crm.models import PatientEvent
from apps.crm.services import adopt_orphan_events, instance_from_kwargs
from apps.reception.models import (
    Document, Examination, Order, OrderInvoice, Patient, Payment,
)
from apps.workshop.models import WorkshopStatusLog

SOURCES = ['patients', 'exams', 'orders', 'payments', 'invoices',
           'documents', 'workshop', 'appointments', 'calls', 'sms']


def _noon(d):
    return timezone.make_aware(datetime.combine(d, time(12, 0)))


def iter_patients():
    for p in Patient.objects.all().iterator(chunk_size=500):
        yield builders.patient_created(p)


def iter_exams():
    for e in Examination.objects.all().iterator(chunk_size=500):
        yield builders.exam_created(e)


def iter_orders():
    qs = Order.objects.exclude(status='draft').prefetch_related('items__service')
    for o in qs.iterator(chunk_size=300):
        yield builders.order_created(o, occurred_at=o.order_date)
        if o.status == 'delivered' and o.delivered_at:
            yield builders.order_status_event(o, 'delivered', occurred_at=_noon(o.delivered_at))


def iter_payments():
    for p in Payment.objects.select_related('order').iterator(chunk_size=500):
        yield builders.payment_added(p)


def iter_invoices():
    for i in OrderInvoice.objects.select_related('order').iterator(chunk_size=500):
        yield builders.invoice_issued(i)


def iter_documents():
    for d in Document.objects.all().iterator(chunk_size=500):
        yield builders.document_uploaded(d)


def iter_workshop():
    qs = WorkshopStatusLog.objects.select_related('item__service')
    for log in qs.iterator(chunk_size=500):
        kw = builders.workshop_log(log)
        if kw:
            yield kw


def iter_appointments():
    qs = AppointmentLog.objects.select_related('appointment')
    for log in qs.iterator(chunk_size=500):
        yield builders.appointment_log(log)


def iter_calls():
    cache = {}
    for log in CallLog.objects.all().iterator(chunk_size=500):
        yield builders.call_log(log, cache)


def iter_sms():
    cache = {}
    for log in SmsLog.objects.all().iterator(chunk_size=500):
        yield builders.sms_log(log, cache)


ITERATORS = {
    'patients': iter_patients, 'exams': iter_exams, 'orders': iter_orders,
    'payments': iter_payments, 'invoices': iter_invoices, 'documents': iter_documents,
    'workshop': iter_workshop, 'appointments': iter_appointments,
    'calls': iter_calls, 'sms': iter_sms,
}


class Command(BaseCommand):
    help = 'پر کردن تاریخچه CRM از داده‌های موجود. چند بار اجرا کردنش بی‌خطر است (dedupe_key).'

    def add_arguments(self, parser):
        parser.add_argument('--only', nargs='+', choices=SOURCES, help='فقط این منابع')
        parser.add_argument('--dry-run', action='store_true', help='فقط شمارش، بدون ذخیره')
        parser.add_argument('--adopt', action='store_true',
                            help='پس از پر شدن، رویدادهای نوبتِ بدون پرونده را به پرونده‌های مطابق وصل کن')
        parser.add_argument('--batch-size', type=int, default=500)

    def handle(self, *args, **opts):
        dry = opts['dry_run']
        size = opts['batch_size']
        valid_patients = set(Patient.objects.values_list('pk', flat=True))

        for name in (opts['only'] or SOURCES):
            created = skipped = errors = 0
            batch = []

            def flush():
                nonlocal created, skipped
                if not batch:
                    return
                keys = [k['dedupe_key'] for k in batch]
                existing = set(PatientEvent.objects.filter(dedupe_key__in=keys)
                               .values_list('dedupe_key', flat=True))
                fresh = [k for k in batch if k['dedupe_key'] not in existing]
                skipped += len(batch) - len(fresh)
                if fresh and not dry:
                    PatientEvent.objects.bulk_create(
                        [instance_from_kwargs(**k) for k in fresh], ignore_conflicts=True)
                created += len(fresh)
                batch.clear()

            it = ITERATORS[name]()
            while True:
                try:
                    kw = next(it)
                except StopIteration:
                    break
                except Exception as exc:
                    errors += 1
                    self.stderr.write(f'[{name}] {exc!r}')
                    continue
                if not kw:
                    continue
                if kw.get('patient_id') not in valid_patients:
                    kw['patient_id'] = None
                batch.append(kw)
                if len(batch) >= size:
                    flush()
            flush()

            self.stdout.write(f'{name:13} جدید: {created:6}  تکراری: {skipped:6}  خطا: {errors}')

        if opts['adopt'] and not dry:
            adopted = 0
            if PatientEvent.objects.filter(patient__isnull=True, appointment__isnull=False).exists():
                for p in Patient.objects.filter(is_active=True).iterator(chunk_size=300):
                    adopted += adopt_orphan_events(p)
            self.stdout.write(self.style.SUCCESS(f'وصل‌شده به پرونده: {adopted}'))

        self.stdout.write(self.style.SUCCESS('پایان' + (' (dry-run)' if dry else '')))
