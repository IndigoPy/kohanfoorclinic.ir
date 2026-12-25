"""استخراج آمار روز از داده‌های موجود سیستم."""
from django.db.models import Sum
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.calls.models import CallLog
from apps.crm.models import FollowUp, PatientEvent, SatisfactionResponse
from apps.reception.models import Examination, Order, OrderItem, Patient, Payment, VisitFee


def collect(day, user):
    calls = CallLog.objects.filter(date__date=day)
    attended = Appointment.objects.filter(date=day, status__in=('waiting', 'completed'))
    done = FollowUp.objects.filter(status='done', completed_by=user, completed_at__date=day)
    manual = PatientEvent.objects.filter(source='manual', created_by=user, occurred_at__date=day)
    delivered = OrderItem.objects.filter(status='delivered', delivered_at=day)
    d = {
        'visit_booked': attended.count(),
        'visit_delivery': attended.filter(appointment_type='delivery').count(),
        'call_answered': calls.filter(call_type='incoming', duration__gt=0).count(),
        'call_missed': calls.filter(call_type__in=('missed', 'rejected')).count(),
        'call_outgoing': calls.filter(call_type='outgoing').count(),
        'new_patients': Patient.objects.filter(created_at__date=day).count(),
        'old_patients': attended.filter(patient__created_at__date__lt=day)
                                .values('patient').distinct().count(),
        'exams': Examination.objects.filter(exam_date__date=day).count(),
        'orders_new': Order.objects.filter(order_date__date=day)
                           .exclude(status__in=('draft', 'cancelled')).count(),
        'orders_delivered': delivered.values('order').distinct().count(),
        'fu_calls': done.exclude(reason='reactivation').count(),
        'revive_calls': done.filter(reason='reactivation').count(),
        'fu_answered': manual.filter(event_type='call_out').count(),
        'fu_failed': manual.filter(event_type='call_no_answer').count(),
        'surveys': SatisfactionResponse.objects.filter(created_at__date=day).count(),
    }
    # وضعیت اقلام «لحظه‌ای» است و فقط برای امروز معتبر است
    if day == timezone.localdate():
        live = OrderItem.objects.exclude(status__in=('draft', 'delivered', 'cancelled'))
        d.update(orders_ready=live.filter(status='ready').count(),
                 orders_late=live.filter(expected_delivery_date__lt=day).count(),
                 orders_faulty=live.filter(status='needs_revision').count(),
                 orders_carried=live.filter(created_at__date__lt=day).count())

    money = {'pay_cash': 0, 'pay_pos': 0, 'pay_online': 0, 'pay_other': 0}
    keys = {'cash': 'pay_cash', 'pos': 'pay_pos', 'online': 'pay_online',
            'snapp_pay': 'pay_online', 'digi_pay': 'pay_online'}
    for qs in (Payment.objects.filter(paid_at__date=day),
               VisitFee.objects.filter(status='paid', paid_at__date=day)):
        for row in qs.order_by().values('method').annotate(s=Sum('amount')):
            money[keys.get(row['method'], 'pay_other')] += int(row['s'] or 0)
    d.update(money)
    return d
