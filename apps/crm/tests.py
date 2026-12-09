from django.test import TestCase

from .models import PatientEvent
from .phones import normalize_phone
from .services import log_event


class NormalizePhoneTests(TestCase):
    def test_formats(self):
        for raw in ['09121234567', '9121234567', '+989121234567', '00989121234567',
                    '989121234567', '۰۹۱۲ ۱۲۳ ۴۵۶۷', '0912-123-4567']:
            self.assertEqual(normalize_phone(raw), '09121234567', raw)

    def test_empty(self):
        self.assertEqual(normalize_phone(''), '')
        self.assertEqual(normalize_phone(None), '')


class LogEventTests(TestCase):
    def test_dedupe(self):
        a = log_event(event_type='note', description='x', dedupe_key='k1')
        b = log_event(event_type='note', description='y', dedupe_key='k1')
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(PatientEvent.objects.count(), 1)

    def test_unknown_type(self):
        with self.assertRaises(ValueError):
            log_event(event_type='nope')


# ───────────── فاز ۲: سیگنال‌ها و وصل‌کردن رویدادهای بدون پرونده ─────────────
import datetime

import jdatetime

from apps.appointments.models import Appointment
from apps.reception.models import Patient


def _patient(case, phone, **kw):
    return Patient.objects.create(case_number=case, first_name='علی', last_name='رضایی',
                                  gender='male', phone=phone, **kw)


class SignalTests(TestCase):
    def test_file_created_and_stage_change(self):
        p = _patient('1405-01-0001', '09121234567')
        self.assertTrue(PatientEvent.objects.filter(patient=p, event_type='file_created').exists())
        p.stage = 'examined'
        p.save(update_fields=['stage', 'updated_at'])
        self.assertTrue(PatientEvent.objects.filter(
            patient=p, event_type='patient_stage_changed').exists())

    def test_patient_resave_without_change_is_silent(self):
        p = _patient('1405-01-0002', '09121234568')
        n = PatientEvent.objects.filter(patient=p).count()
        p.save()
        self.assertEqual(PatientEvent.objects.filter(patient=p).count(), n)

    def _appointment(self, phone):
        return Appointment.objects.create(
            first_name='سارا', last_name='کریمی', phone_number_1=phone,
            date=jdatetime.date(1405, 1, 10), start_time=datetime.time(10, 0),
            appointment_type='new')

    def test_orphan_adopted_when_phone_unique(self):
        self._appointment('09351112233')
        orphan = PatientEvent.objects.get(event_type='appointment_created')
        self.assertIsNone(orphan.patient_id)
        p = _patient('1405-01-0003', '+989351112233')
        orphan.refresh_from_db()
        self.assertEqual(orphan.patient_id, p.pk)

    def test_orphan_not_adopted_when_phone_shared(self):
        _patient('1405-01-0004', '09361112233')          # والد
        self._appointment('09361112233')
        orphan = PatientEvent.objects.get(event_type='appointment_created')
        _patient('1405-01-0005', '09361112233')          # کودک با همان شماره
        orphan.refresh_from_db()
        self.assertIsNone(orphan.patient_id)


# ───────────── فاز ۳: پیگیری‌ها ─────────────
from datetime import timedelta

from django.utils import timezone

from .followups import (
    FollowUpError, cancel_followup, complete_followup, create_followup, snooze_followup,
)
from .models import FollowUp


class FollowUpTests(TestCase):
    def setUp(self):
        self.p = _patient('1405-02-0001', '09121110000')
        self.today = timezone.localdate()

    def test_create_logs_event(self):
        fu = create_followup(reason='call_back', due_date=self.today, patient=self.p)
        self.assertEqual(fu.status, 'open')
        self.assertTrue(PatientEvent.objects.filter(
            patient=self.p, event_type='followup_created').exists())

    def test_invalid_reason(self):
        with self.assertRaises(FollowUpError):
            create_followup(reason='nope', due_date=self.today, patient=self.p)

    def test_complete_with_next(self):
        fu = create_followup(reason='post_exam', due_date=self.today, patient=self.p)
        done, nxt = complete_followup(fu.pk, user=None, result_note='فکر می‌کند',
                                      next_due=self.today + timedelta(days=3))
        self.assertEqual(done.status, 'done')
        self.assertEqual(nxt.reason, 'post_exam')
        self.assertEqual(FollowUp.objects.filter(status='open').count(), 1)
        with self.assertRaises(FollowUpError):      # بسته‌شده دوباره بسته نمی‌شود
            complete_followup(fu.pk, user=None)

    def test_snooze_rules(self):
        fu = create_followup(reason='call_back', due_date=self.today, patient=self.p)
        with self.assertRaises(FollowUpError):
            snooze_followup(fu.pk, user=None, new_due=self.today - timedelta(days=1))
        fu = snooze_followup(fu.pk, user=None, new_due=self.today + timedelta(days=1))
        self.assertEqual(fu.snooze_count, 1)

    def test_cancel_and_auto_key(self):
        a = create_followup(reason='no_show', due_date=self.today, patient=self.p, auto_key='k')
        b = create_followup(reason='no_show', due_date=self.today, patient=self.p, auto_key='k')
        self.assertEqual(a.pk, b.pk)
        cancel_followup(a.pk, user=None, note='انصراف')
        self.assertEqual(FollowUp.objects.get(pk=a.pk).status, 'cancelled')


# ───────────── فاز ۴: تماس/پیامک گوشی و قوانین خودکار ─────────────
from django.test import override_settings

from apps.calls.models import CallLog, SmsLog
from apps.reception.models import Examination, Order

from . import rules


def _call(number, call_type='incoming', duration=30, **kw):
    return CallLog.objects.create(number=number, call_type=call_type,
                                  date=timezone.now(), duration=duration, **kw)


class PhoneSyncTests(TestCase):
    def test_unique_number_links_to_patient(self):
        p = _patient('1405-03-0001', '09121230001')
        _call('+989121230001')
        ev = PatientEvent.objects.get(event_type='call_in')
        self.assertEqual(ev.patient_id, p.pk)
        self.assertEqual(ev.source, 'phone_sync')
        self.assertEqual(ev.contact_phone, '09121230001')
        self.assertFalse(ev.needs_review)

    def test_shared_number_goes_to_review_queue(self):
        a = _patient('1405-03-0002', '09121230002')      # والد
        b = _patient('1405-03-0003', '09121230002')      # کودک با همان شماره
        _call('09121230002')
        ev = PatientEvent.objects.get(event_type='call_in')
        self.assertIsNone(ev.patient_id)
        self.assertTrue(ev.needs_review)
        self.assertEqual(set(ev.data['candidates']), {a.pk, b.pk})

    def test_unknown_number_is_not_stored(self):
        _call('09129999999')
        self.assertFalse(PatientEvent.objects.filter(event_type__startswith='call').exists())

    def test_outgoing_without_duration_is_no_answer(self):
        _patient('1405-03-0004', '09121230004')
        _call('09121230004', call_type='outgoing', duration=0)
        self.assertTrue(PatientEvent.objects.filter(event_type='call_no_answer').exists())

    def test_sms_sent_by_system_not_duplicated(self):
        p = _patient('1405-03-0005', '09121230005')
        log_event(event_type='sms_out', patient=p, description='به: 09121230005\nنوبت شما فردا ساعت ۱۰ است',
                  occurred_at=timezone.now())
        SmsLog.objects.create(number='09121230005', sms_type='sent', date=timezone.now(),
                              body='نوبت شما فردا ساعت ۱۰ است')
        self.assertEqual(PatientEvent.objects.filter(patient=p, event_type='sms_out').count(), 1)


@override_settings(CRM_AUTO_FOLLOWUPS_ENABLED=True)
class AutoRuleTests(TestCase):
    def setUp(self):
        self.p = _patient('1405-04-0001', '09121240001')

    def _appt(self, status='scheduled'):
        return Appointment.objects.create(
            patient=self.p, date=jdatetime.date.fromgregorian(date=timezone.localdate()),
            start_time=datetime.time(10, 0), appointment_type='follow_up', status=status)

    def test_no_show_creates_one_followup(self):
        appt = self._appt()
        appt.status = 'no_show'
        appt.save()                                   # signal → AppointmentLog → rule
        self.assertEqual(FollowUp.objects.filter(auto_key=f'no_show:{appt.pk}').count(), 1)
        rules.run_all()                               # اسکن دوباره، تکراری نمی‌سازد
        self.assertEqual(FollowUp.objects.filter(reason='no_show').count(), 1)

    def test_no_show_closes_when_new_appointment_booked(self):
        appt = self._appt('no_show')
        rules.run_all()
        Appointment.objects.create(
            patient=self.p, date=jdatetime.date.fromgregorian(date=timezone.localdate() + timedelta(days=2)),
            start_time=datetime.time(11, 0), appointment_type='follow_up', status='scheduled')
        rules.run_all()
        self.assertEqual(FollowUp.objects.get(reason='no_show').status, 'done')

    def test_post_exam_rule_and_autoclose(self):
        exam = Examination.objects.create(
            patient=self.p, exam_date=timezone.now() - timedelta(days=5),
            prescription_services={'a': {'type_id': 1}})
        rules.run_all()
        fu = FollowUp.objects.get(auto_key=f'post_exam:{exam.pk}')
        self.assertEqual(fu.status, 'open')
        Order.objects.create(patient=self.p, examination=exam, status='awaiting')
        rules.run_all()
        fu.refresh_from_db()
        self.assertEqual(fu.status, 'done')

    def test_exam_without_prescription_is_ignored(self):
        Examination.objects.create(patient=self.p, exam_date=timezone.now() - timedelta(days=5))
        rules.run_all()
        self.assertFalse(FollowUp.objects.filter(reason='post_exam').exists())

    @override_settings(CRM_AUTO_FOLLOWUPS_ENABLED=False)
    def test_master_switch_off(self):
        self.assertIsNone(rules.run_all())
