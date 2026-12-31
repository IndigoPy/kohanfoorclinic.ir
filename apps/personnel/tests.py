from django.contrib.auth.models import User, Group
from django.test import TestCase
from django.urls import reverse

from .models import DailyReport, StaffRequest
from .roles import RUBRICS
from .scoring import compute


class PersonnelTests(TestCase):
    def login(self, role):
        user, _ = User.objects.get_or_create(username=role)
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        self.client.force_login(user)
        return user

    def test_roles(self):
        for role, rubric in RUBRICS.items():
            user = self.login(role)
            url = reverse('personnel:edit')
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.post(url, {'action':'submit', 'extra_work':'sample'}).status_code, 302)
            report = DailyReport.objects.get(user=user)
            self.assertEqual(report.role, role)
            self.assertEqual(report.data['extra_work'], 'sample')
            self.login('Manager')
            url = reverse('personnel:detail', args=[report.pk])
            self.assertEqual(self.client.get(url).status_code, 200)
            post = {'action':'approve'}
            for _, rows in rubric:
                for code, *_ in rows:
                    post.update({'note_'+code:'sample', 'v_'+code:'yes', 'done_'+code:'4', 'target_'+code:'4'})
            self.client.post(url, post)
            report.refresh_from_db()
            self.assertEqual(report.final_score, 100)
            self.assertEqual(report.coverage, 100)
        for name in ('dashboard', 'monthly', 'list'):
            self.assertEqual(self.client.get(reverse('personnel:'+name)).status_code, 200)

    def test_request_flow(self):
        self.login('Workshop')
        url = reverse('personnel:requests')
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, dict(action='create', kind='extra', estimate='۶۰', date='1400/01/01', description='sample'))
        item = StaffRequest.objects.get()
        decision = dict(action='approved', id=item.pk)
        self.client.post(url, decision)
        item.refresh_from_db()
        self.assertEqual(item.status, 'pending')
        self.login('Reception')
        self.assertNotContains(self.client.get(url), 'sample')
        self.login('Manager')
        self.client.post(url, decision)
        self.client.post(url, dict(decision, action='rejected', response='duplicate'))
        item.refresh_from_db()
        self.assertEqual(item.status, 'approved')
        self.login('Workshop')
        self.client.post(url, dict(id=item.pk, action='complete', start='17:00', end='18:00', result='done'))
        item.refresh_from_db()
        self.assertEqual(item.status, 'completed')

    def test_purchase(self):
        self.login('Reception')
        url = reverse('personnel:requests')
        payload = dict(action='create', kind='purchase', date='1405/01/01', description='paper')
        self.client.post(url, payload)
        self.assertFalse(StaffRequest.objects.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, dict(payload, estimate='۱۲٬۰۰۰'))
        item = StaffRequest.objects.get()
        self.assertEqual(item.estimate, 12000)
        self.login('Manager')
        self.client.post(url, dict(action='rejected', id=item.pk))
        item.refresh_from_db()
        self.assertEqual(item.status, 'pending')

    def test_content_requires_full_coverage(self):
        scores = {k:dict(done=3, note='proof') for k,*_ in RUBRICS['Content'][0][1]}
        self.assertEqual(compute(scores, [], 'Content')['final'], 75)
        scores['media9']['na'] = True
        self.assertIsNone(compute(scores, [], 'Content')['final'])

    def test_assignment_review_and_report(self):
        from .models import Assignment
        from django.utils import timezone
        from apps.reception.utils import to_persian_date_str
        worker = self.login('Workshop')
        url = reverse('personnel:tasks')
        self.login('Manager')
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, dict(action='assign', user=worker.pk, title='repair',
                                   due=to_persian_date_str(timezone.localdate())))
        task = Assignment.objects.get(routine_key=None)
        self.login('Reception')
        self.assertNotContains(self.client.get(url), 'repair')
        self.login('Workshop')
        self.client.post(url, dict(action='start', id=task.pk))
        self.client.post(url, dict(action='submit', id=task.pk, result='fixed'))
        self.login('Manager')
        self.client.post(url, dict(action='return', id=task.pk, feedback='check'))
        self.login('Workshop')
        self.assertContains(self.client.get(url), 'check')
        self.client.post(url, dict(action='submit', id=task.pk, result='checked'))
        self.login('Manager')
        self.client.post(url, dict(action='accept', id=task.pk))
        task.refresh_from_db()
        self.assertEqual(task.status, 'done')
        self.login('Workshop')
        self.client.post(reverse('personnel:edit'), {'action':'submit'})
        report = DailyReport.objects.get()
        self.assertEqual(report.data['_tasks'][0]['result'], 'checked')
        self.assertContains(self.client.get(reverse('personnel:detail', args=[report.pk])), 'checked')

    def test_calendar_and_overtime(self):
        from datetime import time
        from .models import Shift
        from .hours import bounds, balance
        user = self.login('Workshop')
        manager = self.login('Manager')
        url = reverse('personnel:calendar') + f'?user={user.pk}&year=1400&month=1'
        self.assertEqual(self.client.get(url).status_code, 200)
        post = dict(first='1400/01/01', last='1400/01/31', weekday=list(range(7)), mode='off')
        self.client.post(url, post)
        self.assertEqual(Shift.objects.count(), 31)
        post.update(mode='work', start='08:00', end='16:00', last='1400/01/02')
        self.client.post(url, post)
        day, stop = bounds(1400, 1)
        self.assertEqual(balance(user, 1400, 1)['required'], '16:00')
        from datetime import timedelta
        StaffRequest.objects.create(user=user, kind='leave', date=day+timedelta(days=1), status='approved')
        DailyReport.objects.create(user=user, date=day, start_time=time(8), end_time=time(17), status='approved')
        for h in (16, 17):
            StaffRequest.objects.create(user=user, kind='extra', date=day, status='completed',
                                        start=time(h), end=time(18))
        DailyReport.objects.create(user=user, date=stop, start_time=time(8), end_time=time(17), status='approved')
        hours = balance(user, 1400, 1)
        self.assertEqual((hours['worked'], hours['required'], hours['overtime']), ('10:00', '08:00', '02:00'))
        self.assertFalse(hours['provisional'])
        req = StaffRequest.objects.create(user=user, date=day, kind='overtime')
        requests = reverse('personnel:requests')
        self.assertContains(self.client.get(requests), '02:00')
        self.client.post(requests, dict(id=req.pk, action='approved'))
        req.refresh_from_db()
        self.assertIn('02:00', req.result)
        duplicate = StaffRequest.objects.create(user=user, date=day+timedelta(days=2), kind='overtime')
        self.client.post(requests, dict(id=duplicate.pk, action='approved'))
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.status, 'pending')
        self.login('Workshop')
        self.client.post(url, dict(post, end='21:00'))
        self.assertEqual(Shift.objects.get(date=day).end, time(16))

    def test_partial_schedule(self):
        from .hours import balance, bounds
        worker = self.login('Workshop')
        day, _ = bounds(1399, 12)
        data = balance(worker, 1399, 12)
        self.assertEqual(data['unplanned'], 30)
        self.assertIsNone(data['overtime'])
        item = StaffRequest.objects.create(kind='overtime', user=worker, date=day)
        self.login('Manager')
        self.client.post(reverse('personnel:requests'), dict(id=item.pk, action='approved'))
        item.refresh_from_db()
        self.assertEqual(item.status, 'pending')

    def test_shift_reminders(self):
        from datetime import time
        from unittest.mock import patch
        from django.core.management import call_command
        from django.utils import timezone
        from .models import Shift
        user = self.login('Workshop')
        manager = self.login('Manager')
        day = timezone.localdate()
        shift = Shift.objects.create(user=user, planner=manager, date=day)
        with patch('apps.personnel.management.commands.remind_reports.notify_users') as notify:
            call_command('remind_reports')
            self.assertEqual(notify.call_args.args[0], [])
            shift.start, shift.end = time(9), time(16)
            shift.save()
            call_command('remind_reports')
            self.assertEqual(notify.call_args.args[0], [user])
            StaffRequest.objects.create(user=user, date=day, kind='leave', status='approved')
            call_command('remind_reports')
            self.assertEqual(notify.call_args.args[0], [])

    def test_attendance_and_dashboard(self):
        from datetime import datetime, time
        from unittest.mock import patch
        from django.utils import timezone
        from .models import Attendance, Shift
        from .hours import balance, bounds
        worker = self.login('Workshop')
        manager = self.login('Manager')
        day, _ = bounds(1401, 2)
        Shift.objects.create(user=worker, date=day, start=time(8), end=time(16), planner=manager)
        DailyReport.objects.create(user=worker, date=day, status='approved', start_time=time(7), end_time=time(19))
        url = reverse('personnel:attendance')
        self.login('Workshop')
        with patch('apps.personnel.attendance.timezone.localtime', wraps=timezone.localtime) as local:
            local.return_value = timezone.make_aware(datetime.combine(day, time(8)))
            self.client.post(url, {'action':'in', 'start':'01:00'})
            self.client.post(url, {'action':'in'})
            row = Attendance.objects.get()
            self.assertEqual(row.start, time(8))
            self.assertTrue(balance(worker, 1401, 2)['open_entries'])
            local.return_value = timezone.make_aware(datetime.combine(day, time(12)))
            self.client.post(url, {'action':'out', 'id':row.pk})
            local.return_value = timezone.make_aware(datetime.combine(day, time(13)))
            self.client.post(url, {'action':'in'})
            local.return_value = timezone.make_aware(datetime.combine(day, time(16)))
            self.client.post(url, {'action':'out', 'id':Attendance.objects.get(end=None).pk})
        self.assertEqual(balance(worker, 1401, 2)['worked'], '07:00')
        self.assertContains(self.client.get(url), '08:00:00')
        self.login('Reception')
        self.assertNotContains(self.client.get(url+f'?user={worker.pk}'), '08:00:00')
        self.assertNotContains(self.client.get(reverse('personnel:dashboard')), 'staff-search')
        self.login('Manager')
        self.assertContains(self.client.get(reverse('personnel:dashboard')), 'staff-search')

    def test_hourly_leave(self):
        from datetime import time
        from .models import Attendance, Shift
        from .hours import bounds, balance
        user = self.login('Workshop')
        manager = self.login('Manager')
        day, _ = bounds(1401, 3)
        Shift.objects.create(user=user, planner=manager, date=day, start=time(8), end=time(16))
        Attendance.objects.create(user=user, date=day, start=time(8), end=time(16))
        self.login('Workshop')
        url = reverse('personnel:requests')
        payload = dict(action='create', kind='hourly', date='1401/03/01', description='appointment',
                       start='07:30', end='10:00')
        self.client.post(url, payload)
        self.assertFalse(StaffRequest.objects.exists())
        self.client.post(url, dict(payload, start='08:30'))
        self.client.post(url, dict(payload, start='09:00'))
        self.client.post(url, dict(payload, kind='leave'))
        item = StaffRequest.objects.get()
        self.assertEqual(balance(user, 1401, 3)['required'], '08:00')
        self.login('Manager')
        self.assertContains(self.client.get(url), '08:30')
        self.client.post(url, dict(action='approved', id=item.pk))
        data = balance(user, 1401, 3)
        self.assertEqual((data['hourly'], data['required'], data['worked']), ('01:30','06:30','06:30'))
        self.assertFalse(data['pending_leave'])

    def test_manager_close(self):
        from datetime import time
        from .models import Attendance
        from .hours import bounds
        worker = self.login('Workshop')
        day, _ = bounds(1401, 4)
        row = Attendance.objects.create(user=worker, date=day, start=time(9))
        manager = self.login('Manager')
        url = reverse('personnel:attendance') + f'?user={worker.pk}'
        self.assertContains(self.client.get(url), '09:00:00')
        payload = dict(action='close', id=row.pk, end='14:00')
        self.client.post(url, payload)
        row.refresh_from_db()
        self.assertIsNone(row.end)
        self.client.post(url, dict(payload, reason='missed'))
        row.refresh_from_db()
        self.assertEqual((row.end, row.closed_by, row.reason), (time(14), manager, 'missed'))

    def test_record_and_payroll(self):
        from datetime import time, timedelta
        from .models import Attendance, Shift, Payroll, MonthlyApproval
        from .hours import bounds
        worker = self.login('WorkshopLead')
        owner = self.login('Owner')
        url = reverse('personnel:record') + f'?year=1401&month=1&user={worker.pk}'
        start, stop = bounds(1401, 1)
        for i in range((stop-start).days):
            Shift.objects.create(user=worker, date=start+timedelta(days=i), planner=owner,
                start=time(8) if i<2 else None, end=time(16) if i<2 else None)
        Attendance.objects.create(user=worker, date=start, start=time(8,20), end=time(15,45))
        StaffRequest.objects.create(user=worker, date=start+timedelta(days=1), kind='leave', status='approved')
        self.client.post(url, dict(action='profile', code='abc', job='lead', hired='1400/01/01'))
        self.client.post(url, dict(action='policy', quota='100', minutes='0', late='5', early='10'))
        page = self.client.get(url)
        self.assertEqual(page.context['leave']['remaining'], '92:00')
        self.assertEqual(page.context['hours']['late'], '00:15')
        self.assertEqual(page.context['hours']['early'], '00:05')
        from .models import PayrollRule, Charge
        rule = PayrollRule.objects.create(year=1401,month=1,source='test',enabled=True)
        for kind in ('employee','employer','tax'):
            Charge.objects.create(rule=rule,kind=kind,title=kind,rate=0)
        amounts = dict(action='save', salary='۱۰۰۰۰', overtime_rate='600', bonus_base='1000',
                       additions='200', deductions='300', note='private-note')
        self.client.post(url, amounts)
        self.client.post(url, dict(action='final'))
        self.assertIsNone(Payroll.objects.get().approved_at)
        self.login('WorkshopLead')
        self.assertNotContains(self.client.get(url), 'private-note')
        self.login('Owner')
        MonthlyApproval.objects.create(user=worker, year=1401, month=1, score=92, valid_days=1,
                                       bonus_percent=80, approved_by=owner)
        self.client.post(url, dict(action='final'))
        self.assertEqual(Payroll.objects.get().snapshot['total'], 10700)
        rule.charges.update(rate=5)
        self.assertEqual(self.client.get(url).context['slip']['total'], 10700)
        self.login('Manager')
        self.assertNotContains(self.client.get(url), 'private-note')
        self.login('Reception')
        self.assertNotContains(self.client.get(url), 'private-note')
        self.login('WorkshopLead')
        self.assertContains(self.client.get(url), 'private-note')

    def test_auto_charges(self):
        from django.core.exceptions import ValidationError
        from .models import PayrollRule, Charge
        from .charges import deductions
        rule = PayrollRule.objects.create(year=1402,month=3,source='sample',enabled=True,
            exemption=1000,insurance_cap=5000,deductible=50)
        income = dict(salary=8000,extra=1000,bonus=250,additions=0)
        with self.assertRaises(ValidationError):
            deductions(1402,2,income)
        for kind,rate in [('employee',10),('employer',20),('tax',10)]:
            Charge.objects.create(rule=rule,kind=kind,title=kind,rate=rate)
        Charge.objects.create(rule=rule,kind='tax',title='second',threshold=3000,rate=20)
        Charge.objects.create(rule=rule,kind='other',title='fixed',rate=0,amount=50)
        data = deductions(1402,4,income)
        self.assertEqual((data['employee'],data['employer'],data['tax'],data['withheld']), (500,1000,1300,1850))
        Charge.objects.create(rule=rule,kind='tax',title='duplicate',threshold=3000,rate=5)
        with self.assertRaises(ValidationError):
            deductions(1402,4,income)

    def test_admin_rule_entry(self):
        from .models import PayrollRule
        admin = User.objects.create_superuser(username='admin-test', password=None)
        self.client.force_login(admin)
        url = reverse('admin:personnel_payrollrule_add')
        self.assertEqual(self.client.get(url).status_code, 200)
        data = {'year':1404,'month':1,'enabled':'on','source':'test','exemption':0,'insurance_floor':0,
                'deductible':0,'charges-TOTAL_FORMS':3,'charges-INITIAL_FORMS':0,'_save':'save'}
        for i,k in enumerate(('employee','employer','tax')):
            for field,value in dict(title=k,kind=k,rate=1,threshold=0,amount=0,salary='on').items():
                data[f'charges-{i}-{field}'] = value
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.assertEqual(PayrollRule.objects.get().charges.count(),3)

    def test_routines(self):
        from datetime import time
        from django.utils import timezone
        from apps.crm.models import FollowUp
        from .models import Shift, Assignment
        from .routines import sync
        manager = self.login('Manager')
        worker = self.login('Workshop')
        user = self.login('Reception')
        day = timezone.localdate()
        Shift.objects.create(user=user, planner=manager, date=day, start=time(9), end=time(16))
        Shift.objects.create(user=worker, planner=manager, date=day)
        fu = FollowUp.objects.create(reason='manual',due_date=day)
        self.assertEqual(sync(),3)
        self.assertEqual(sync(),0)
        fu.refresh_from_db()
        self.assertEqual(fu.assigned_to,user)
        self.assertFalse(Assignment.objects.filter(user=worker).exists())
        self.assertContains(self.client.get(reverse('personnel:tasks')), 'تماس‌های بی‌پاسخ')
        fu.status = 'done'
        fu.save()
        sync()
        self.assertEqual(Assignment.objects.get(routine_key=f'follow:{fu.pk}').status,'cancelled')
