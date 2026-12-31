"""Build the current shift's work queue. Stable keys keep repeat runs idempotent."""
from collections import defaultdict
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.crm.models import FollowUp
from apps.crm.rules import scan_ready_delivery, has_delivery_appointment
from apps.reception.models import OrderItem
from .models import Assignment, Shift, StaffRequest
from .roles import role_for, staff_users


DAILY = {
    'Reception': [('پاسخ‌گویی و پیگیری تماس‌های بی‌پاسخ', 'نتیجه تماس و زمان پیگیری بعدی را ثبت کنید.'),
                  ('هماهنگی نوبت‌های فردا', 'تأیید، لغو و تغییر زمان نوبت‌ها را بررسی کنید.')],
    'Workshop': [('کنترل کیفیت و تحویل شیفت', 'موارد ناقص، ایرادها و ادامه کار را ثبت کنید.')],
    'WorkshopLead': [('اولویت‌بندی و تقسیم سفارش‌ها', 'موعد تحویل، کارهای معوق و ظرفیت تیم را بررسی کنید.'),
                     ('کنترل نهایی و اعلام کسری‌ها', 'کیفیت محصول، مواد اولیه و وضعیت دستگاه‌ها را بررسی کنید.')],
    'Content': [('بررسی تقویم انتشار و پیام‌ها', 'خروجی امروز و لینک محتوا را ثبت کنید.')],
}


@transaction.atomic
def sync():
    today = timezone.localdate()
    shifts = dict(Shift.objects.filter(date=today).values_list('user_id', 'start'))
    away = set(StaffRequest.objects.filter(date=today, kind='leave', status='approved')
               .values_list('user_id', flat=True))
    teams = defaultdict(list)
    existing = {t.routine_key: t for t in Assignment.objects.filter(routine_key__isnull=False)
                .exclude(routine_key__startswith='daily:')}
    created = 0

    def assign(key, user, title, instructions='', url='', due=today, urgent=False):
        nonlocal created
        task, new = Assignment.objects.get_or_create(routine_key=key, defaults=dict(
            user=user, title=title, instructions=instructions, source_url=url, due=due, urgent=urgent))
        created += int(new)
        return task

    for user in staff_users().filter(is_active=True).order_by('pk'):
        if user.pk in away or not shifts.get(user.pk, today.weekday() != 4):
            continue
        role = role_for(user)
        teams[role].append(user)
        for index, (title, description) in enumerate(DAILY[role]):
            assign(f'daily:{today}:{role}:{user.pk}:{index}', user, title, description)

    reception = teams['Reception']
    if reception:
        scan_ready_delivery()
        by_id = {u.pk:u for u in reception}
        queue = FollowUp.objects.filter(status='open', due_date__lte=today).select_related('order')
        for i, fu in enumerate(queue.order_by('due_date', 'pk')):
            ready = fu.reason == 'ready_delivery'
            if ready and (not fu.order or fu.order.status != 'ready' or has_delivery_appointment(fu.patient_id)):
                continue
            key = f'follow:{fu.pk}'
            user = by_id.get(fu.assigned_to_id) if fu.assigned_to_id else reception[i % len(reception)]
            if not user:
                continue
            if not fu.assigned_to_id:
                if not FollowUp.objects.filter(pk=fu.pk, assigned_to=None, status='open').update(assigned_to=user):
                    continue
            title = f'تماس برای تحویل سفارش #{fu.order_id}' if ready else f'پیگیری #{fu.pk} • {fu.reason_label}'
            task = assign(key, user, title, 'نتیجه تماس را در بخش پیگیری‌ها ثبت کنید.',
                reverse('crm:followup-list') + '?scope=due&assignee=me&reason=' + fu.reason,
                fu.due_date, fu.priority == 'high' or fu.due_date < today)
            if task.status in ('open','doing') and task.user_id != user.pk:
                task.user = user
                task.save(update_fields=['user'])

    workers = teams['Workshop'] or teams['WorkshopLead']
    stages = ['workshop_queue','manufacturing','fitting_completed','needs_revision','qc_pending','qc_approved']
    items = OrderItem.objects.filter(status__in=stages).exclude(order__status__in=['draft','cancelled','delivered'])
    live = set()
    if workers:
        for i, item in enumerate(items.order_by('expected_delivery_date','pk')):
            key = f'item:{item.pk}'
            live.add(key)
            due = item.expected_delivery_date or today
            assign(key, workers[i % len(workers)], f'آماده‌سازی سفارش #{item.order_id} • قلم {item.pk}',
                   item.get_status_display(), reverse('workshop:order-detail', args=[item.order_id]),
                   due, due <= today or item.priority in ('fast','urgent'))

    active = [t for t in existing.values() if t.status in ('open','doing')]
    ids = [int(t.routine_key.split(':')[1]) for t in active if t.routine_key.startswith('follow:')]
    followups = FollowUp.objects.in_bulk(ids)
    for task in active:
        key = task.routine_key
        stale = False
        if key.startswith('item:') and workers:
            stale = key not in live
        elif key.startswith('follow:'):
            fu = followups.get(int(key.split(':')[1]))
            stale = not fu or fu.status != 'open' or (fu.reason == 'ready_delivery' and
                (not fu.order or fu.order.status != 'ready' or has_delivery_appointment(fu.patient_id)))
        if stale:
            Assignment.objects.filter(pk=task.pk,status__in=['open','doing']).update(
                status='cancelled',feedback='از صف منبع خارج شد.')
    return created
