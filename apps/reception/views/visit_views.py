from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from ..models import Patient, Examination
from ..models.orders import PaymentAccount, PaymentMethod
from ..models.visit import VisitFee
from ..utils import normalize_digits


def _amount(raw):
    try:
        v = Decimal(normalize_digits(raw).replace(',', '').strip() or '0')
    except InvalidOperation:
        raise ValueError('مبلغ نامعتبر است.')
    if v < 0:
        raise ValueError('مبلغ نمی‌تواند منفی باشد.')
    return v


def _apply_payment(fee, request):
    method = request.POST.get('method', PaymentMethod.CASH)
    if method not in dict(PaymentMethod.choices):
        method = PaymentMethod.CASH
    acc = request.POST.get('account')
    fee.method = method
    fee.account = PaymentAccount.objects.filter(id=acc).first() if acc else None
    fee.reference_number = request.POST.get('reference_number', '').strip()
    fee.received_by = request.user
    fee.status = VisitFee.STATUS_PAID
    fee.paid_at = timezone.now()
    fee.valid_until = None          # در save() دوباره محاسبه می‌شود


@require_POST
@login_required
@group_required('Reception', 'Examiner')
def add_visit_fee(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)
    action = request.POST.get('action', 'pay')          # pay | unpaid | waive
    try:
        amount = _amount(request.POST.get('amount', ''))
        if action == 'pay' and amount <= 0:
            raise ValueError('برای دریافت، مبلغ باید بیشتر از صفر باشد (برای رایگان از «معاف» استفاده کنید).')
        if action == 'waive' and not request.POST.get('notes', '').strip():
            raise ValueError('برای معافیت، نوشتن دلیل الزامی است.')
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('reception:patient-detail', patient_id=patient.id)

    exam = None
    if request.POST.get('exam_id', '').isdigit():
        exam = Examination.objects.filter(id=request.POST['exam_id'], patient=patient).first()

    fee = VisitFee(
        patient=patient, examination=exam, amount=0 if action == 'waive' else amount,
        reason=request.POST.get('reason') or VisitFee.suggested_reason(patient),
        notes=request.POST.get('notes', '').strip(), created_by=request.user,
    )
    if action == 'pay':
        _apply_payment(fee, request)
    elif action == 'waive':
        fee.status = VisitFee.STATUS_WAIVED
        fee.received_by = request.user
    fee.save()
    messages.success(request, 'حق ویزیت ثبت شد.')
    return redirect('reception:patient-detail', patient_id=patient.id)


@require_POST
@login_required
@group_required('Reception', 'Examiner')
def pay_visit_fee(request, fee_id):
    fee = get_object_or_404(VisitFee, id=fee_id, status=VisitFee.STATUS_UNPAID)
    try:
        fee.amount = _amount(request.POST.get('amount', '')) or fee.amount
        if fee.amount <= 0:
            raise ValueError('مبلغ باید بیشتر از صفر باشد.')
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('reception:patient-detail', patient_id=fee.patient_id)
    _apply_payment(fee, request)
    fee.save()
    messages.success(request, 'حق ویزیت دریافت شد.')
    return redirect('reception:patient-detail', patient_id=fee.patient_id)


@require_POST
@login_required
@group_required('Examiner')          # فقط مدیر، مثل ویرایش/حذف پرداخت‌ها
def cancel_visit_fee(request, fee_id):
    fee = get_object_or_404(VisitFee, id=fee_id)
    fee.status = VisitFee.STATUS_CANCELLED
    fee.save(update_fields=['status', 'updated_at'])
    messages.success(request, 'حق ویزیت لغو شد.')
    return redirect('reception:patient-detail', patient_id=fee.patient_id)