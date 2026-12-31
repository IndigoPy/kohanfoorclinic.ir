# reception/views/order_views
import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.workshop.services.specs import get_spec_context

from ..models import *  # noqa: F401,F403
from ..models.orders import OrderService
from ..models.services import compute_item_price
from ..utils import to_persian_date_str

logger = logging.getLogger(__name__)


def is_manager(user):
    """فقط سوپریوزر یا عضو گروه Examiner اجازه ویرایش/حذف تراکنش دارد"""
    return user.is_superuser or user.groups.filter(name='Examiner').exists()


# =====================================================================
# ویزارد ثبت سفارش: توابع مشترک
# =====================================================================

LOCKED_FOR_FULL_EDIT = ('delivered', 'cancelled', 'manufacturing', 'ready')
EDITABLE_ITEM_STATUSES = ('draft', 'pending')


def _fmt_spec_rows(rows):
    out = []
    for r in rows:
        value = r['value']
        if r['type'] == 'checkbox':
            value = 'دارد' if value else 'ندارد'
        elif value in ('', None):
            continue
        out.append({'label': r['label'], 'value': str(value)})
    return out


def _specs_summary(item):
    """خلاصه‌ی فقط‌خواندنی مشخصات/اندازه‌های ثبت‌شده توسط کارگاه."""
    ctx = get_spec_context(item)
    return {
        'different': ctx['different'],
        'dynamic': _fmt_spec_rows(ctx['dynamic_fields']),
        'same': _fmt_spec_rows(ctx['same_fields']),
        'right': _fmt_spec_rows(ctx['right_fields']),
        'left': _fmt_spec_rows(ctx['left_fields']),
    }


def _item_payload(**kw):
    data = {
        'item_id': None, 'service_id': None, 'service_name': '',
        'quantity': 1, 'unit_price': 0, 'discount': 0,
        'send_to': 'manufacturer', 'priority': 'normal',
        'delivery_date': '', 'notes': '', 'status': 'pending',
        'locked': False, 'has_size': False, 'has_schema': False,
        'specs_status': 'pending', 'specs': None, 'suggested_price': None,
        'designs': [], 'source': 'manual',
        'send_to_confirmed': False,
        'default_price': None,
        'base_price': 0,
        'extras': [],
    }
    data.update(kw)
    return data


def _design_payload(d, coef=None, side=''):
    unit, c, line = d.line(coef)
    return {
        'design_id': d.id, 'name': d.name, 'kind': d.kind,
        'has_coefficient': d.has_coefficient, 'coefficient_unit': d.coefficient_unit,
        'unit_price': float(unit), 'coefficient': float(c), 'price': float(line),
        'side': side,
    }


def _extras_payload(pr):
    return [{'label': e['label'], 'amount': float(e['amount'])} for e in pr['extras']]


def _has_schema(svc):
    return bool(svc.measurements.all()) or bool(svc.dynamic_fields.all())


def _items_from_order(order):
    items = (order.items
             .select_related('service', 'variant')
             .prefetch_related('designs__design',
                               'service__measurements', 'service__dynamic_fields')
             .order_by('id'))
    payload = []
    for item in items:
        svc = item.service
        has_schema = _has_schema(svc)
        pr = item._pricing()
        suggested = item.suggested_size_price

        # ریز قیمت فقط وقتی نشان داده می‌شود که با قیمت واقعی قلم بخواند
        # (اگر منشی قیمت را دستی تغییر داده، ریز گمراه‌کننده است)
        matches = round(pr['unit_price']) == round(item.price_at_order)

        payload.append(_item_payload(
            item_id=item.id, service_id=svc.id, service_name=svc.name,
            quantity=item.quantity,
            unit_price=float(item.price_at_order), discount=float(item.discount),
            send_to=item.send_to, priority=item.priority,
            delivery_date=item.delivery_date or '', notes=item.notes,
            status=item.status,
            locked=item.status not in EDITABLE_ITEM_STATUSES,
            has_size=svc.has_size, has_schema=has_schema,
            specs_status=item.specs_status,
            specs=_specs_summary(item) if has_schema else None,
            suggested_price=float(suggested) if suggested is not None else None,
            send_to_confirmed=item.send_to_confirmed,
            default_price=float(pr['unit_price']),
            base_price=float(pr['base']) if matches else 0,
            extras=_extras_payload(pr) if matches else [],
            designs=[{
                'design_id': d.design_id, 'name': d.design.name, 'kind': d.design.kind,
                'has_coefficient': d.design.has_coefficient,
                'coefficient_unit': d.design.coefficient_unit,
                # سفارش‌های قدیمی unit_price_at_order ندارند
                'unit_price': float(d.unit_price_at_order or d.price_at_order),
                'coefficient': float(d.coefficient),
                'price': float(d.price_at_order),
                'side': d.side or '',
            } for d in item.designs.all()],
            source='order',
        ))
    return payload


def _items_from_exam(exam):
    """سفارش جدید بدون اندازه‌گیری: اقلام از تجویز معاینه پیش‌پر می‌شوند."""
    data = exam.prescription_services or {}
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = {}

    payload = []
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        try:
            svc = Services.objects.prefetch_related(
                'measurements', 'dynamic_fields').get(pk=int(entry.get('type_id')))
        except (TypeError, ValueError, Services.DoesNotExist):
            continue

        designs = []
        coefs = entry.get('design_coefs') or {}
        for side, key, ck in (('', 'designs', 'both'),
                              ('left', 'designs_left', 'left'),
                              ('right', 'designs_right', 'right')):
            for d in Design.objects.filter(id__in=entry.get(key) or []):
                designs.append(_design_payload(d, (coefs.get(ck) or {}).get(str(d.id)), side))

        try:
            quantity = max(1, int(entry.get('quantity') or 1))
        except (TypeError, ValueError):
            quantity = 1

        # قیمت پایه + گزینه‌های انتخاب‌شده‌ی درمانگر (نوع روکش، نوع کفی، ...)
        dyn = entry.get('dynamic_fields') or {}
        pr = compute_item_price(svc, dyn)
        payload.append(_item_payload(
            service_id=svc.id, service_name=svc.name, quantity=quantity,
            unit_price=float(pr['unit_price']), default_price=float(svc.unit_price or 0),
            base_price=float(pr['base']),
            extras=[{'label': e['label'], 'amount': float(e['amount'])} for e in pr['extras']],
            status='pending', has_size=svc.has_size,
            has_schema=bool(svc.measurements.all()) or bool(svc.dynamic_fields.all()),
            designs=designs, source='exam',
        ))
        
    return payload


def _wizard_context(*, patient, exam=None, order=None):
    if order is not None:
        items = _items_from_order(order)
    elif exam is not None:
        items = _items_from_exam(exam)
    else:
        items = []

    services = (Services.objects.filter(is_active=True)
                .prefetch_related('measurements', 'dynamic_fields').order_by('name'))
    designs = (Design.objects.filter(is_active=True)
               .prefetch_related('services').order_by('priority', 'name'))

    today = to_persian_date_str(timezone.now())
    return {
        'patient': patient,
        'exam': exam,
        'order': order,
        'is_edit': order is not None and order.status != 'draft',
        'can_autosave': order is None or order.status == 'draft',
        'has_invoice': bool(order and OrderInvoice.objects.filter(order=order).exists()),
        'total_paid': order.total_paid if order else 0,
        'persian_order_date': to_persian_date_str(order.order_date) if order else today,
        'wizard_items': items,
        'services_data': [{
            'id': s.id, 'name': s.name, 'price': float(s.unit_price or 0),
            'has_size': s.has_size,
            'has_schema': _has_schema(s),
        } for s in services],
        'designs_data': [{
            'id': d.id, 'name': d.name, 'price': float(d.price or 0),
            'service_ids': [s.id for s in d.services.all()],
            'kind': d.kind, 'has_coefficient': d.has_coefficient,
            'coefficient_unit': d.coefficient_unit,
            'default_coefficient': float(d.default_coefficient),
        } for d in designs],
    }


def _resume_draft(patient, exam, user):
    return (Order.objects
            .filter(patient=patient, examination=exam, status='draft',
                    measurement_status='none', created_by=user)
            .order_by('-id').first())


def _json_error(message, status=400):
    return JsonResponse({'status': 'error', 'message': message}, status=status)


def _wizard_post(request, *, patient, exam, order=None):
    """
    ذخیره‌ی پیش‌نویس یا ثبت نهایی (همیشه AJAX).
    order: سفارش موجود در مسیر ویرایش؛ None یعنی ایجاد یا ادامه‌ی پیش‌نویس.
    """
    is_draft = request.POST.get('is_draft') == '1'
    raw = request.POST.get('order_data')
    if not raw:
        return _json_error('داده‌های سفارش دریافت نشد.')
    try:
        order_data = json.loads(raw)
    except json.JSONDecodeError:
        return _json_error('ساختار اطلاعات سفارش معتبر نیست.')
    if not isinstance(order_data, dict):
        return _json_error('ساختار اطلاعات سفارش معتبر نیست.')

    try:
        with transaction.atomic():
            target = order
            if target is None:
                requested_id = order_data.get('order_id')
                if requested_id:
                    target = (Order.objects.select_for_update()
                              .filter(id=requested_id, patient=patient, examination=exam)
                              .first())
                    if target is None:
                        return _json_error(
                            'پیش‌نویس موردنظر پیدا نشد یا متعلق به این پرونده نیست.', 404)
                    if target.status != 'draft':
                        raise ValueError(
                            'این سفارش قبلاً ثبت نهایی شده است؛ از «ویرایش کلی» استفاده کنید.')

            if (target is not None and target.status == 'draft'
                    and target.measurement_status == 'requested'):
                raise ValueError(
                    'پرونده در مرحله‌ی اندازه‌گیری کارگاه است و تا بازگشت آن قابل ثبت نیست.')
            if is_draft and target is not None and target.status != 'draft':
                raise ValueError('سفارش ثبت‌شده را نمی‌توان به پیش‌نویس برگرداند.')

            if target is None and exam is not None and Order.objects.filter(
                    examination=exam, status='draft').exclude(measurement_status='none').exists():
                raise ValueError('این معاینه در جریان اندازه‌گیری کارگاه است؛ از همان پرونده ادامه دهید.')

            order_data.update(
                order_id=target.id if target else None,
                patient=patient,
                examination=exam,
                created_by=(target.created_by if target and target.created_by else request.user),
            )
            saved = OrderService.create_or_update_from_wizard(
                order_data=order_data, is_draft=is_draft)
    except ValueError as exc:
        return _json_error(str(exc))
    except Http404:
        return _json_error('خدمت یا طراحی انتخاب‌شده معتبر نیست.', 404)
    except Exception:
        logger.exception('wizard order save failed')
        return _json_error('خطای غیرمنتظره در ذخیره‌ی سفارش. لطفاً دوباره تلاش کنید.', 500)

    return JsonResponse({
        'status': 'saved' if is_draft else 'success',
        'order_id': saved.id,
        'item_ids': getattr(saved, 'saved_item_ids', []),
    })


# =====================================================================
# ویوهای ویزارد
# =====================================================================

@login_required
@group_required('Reception')
def create_order_from_exam(request, exam_id):
    exam = get_object_or_404(Examination.objects.select_related('patient'), id=exam_id)
    patient = exam.patient

    if request.method == 'POST':
        return _wizard_post(request, patient=patient, exam=exam)

    measured = (Order.objects.filter(examination=exam, status='draft')
                .exclude(measurement_status='none').order_by('-id').first())
    if measured:
        if measured.measurement_status == 'requested':
            messages.warning(
                request, 'این معاینه برای اندازه‌گیری به کارگاه ارسال شده و هنوز برنگشته است.')
            return redirect('reception:patient-detail', patient_id=patient.id)
        return redirect('reception:edit-order', order_id=measured.id)

    draft = None if request.GET.get('new') else _resume_draft(patient, exam, request.user)
    return render(request, 'reception/create_order_from_exam.html',
                  _wizard_context(patient=patient, exam=exam, order=draft))


@login_required
@group_required('Reception')
def create_direct_order(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)

    if request.method == 'POST':
        return _wizard_post(request, patient=patient, exam=None)

    draft = None if request.GET.get('new') else _resume_draft(patient, None, request.user)
    return render(request, 'reception/create_order_from_exam.html',
                  _wizard_context(patient=patient, exam=None, order=draft))


@login_required
@group_required('Reception')
def edit_order(request, order_id):
    order = get_object_or_404(
        Order.objects.select_related('patient', 'examination'), id=order_id)

    if order.status in LOCKED_FOR_FULL_EDIT:
        messages.error(
            request,
            'این سفارش وارد مرحله ساخت یا تحویل شده و دیگر قابل ویرایش کامل نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    if order.status == 'draft' and order.measurement_status == 'requested':
        messages.warning(
            request,
            'این سفارش در مرحله اندازه‌گیری کارگاه است؛ بعد از بازگشت پرونده می‌توانید ادامه دهید.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    if request.method == 'POST':
        return _wizard_post(request, patient=order.patient,
                            exam=order.examination, order=order)

    return render(request, 'reception/create_order_from_exam.html',
                  _wizard_context(patient=order.patient, exam=order.examination, order=order))


def create_order(request, *args, **kwargs):
    """مسیر قدیمی (در urls.py هنوز ثبت است)؛ ویزارد جدید جایگزینش شده."""
    raise Http404


@login_required
@group_required('Reception')
@require_POST
def delete_order(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    patient_id = order.patient_id

    if (order.status != 'draft'
            or order.measurement_status == 'requested'
            or order.payments.exists()
            or OrderInvoice.objects.filter(order=order).exists()):
        messages.error(
            request,
            'فقط سفارش پیش‌نویسِ بدون پرداخت، بدون فاکتور و خارج از صف اندازه‌گیری قابل حذف است.')
        return redirect('reception:patient-detail', patient_id=patient_id)

    order.delete()
    messages.success(request, f"سفارش شماره {order_id} با موفقیت حذف شد.")
    return redirect('reception:patient-detail', patient_id=patient_id)


# =====================================================================
# پرداخت و فاکتور
# =====================================================================

@require_POST
@login_required
@group_required('Reception', 'Examiner')
def add_payment(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    if order.status == 'draft':
        messages.error(request, 'سفارش پیش‌نویس هنوز ثبت نهایی نشده؛ پرداخت و فاکتور ممکن نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)
    try:
        amount = Decimal(request.POST.get('amount', '0'))
        if amount <= 0:
            raise ValueError('مبلغ پرداخت باید بزرگتر از صفر باشد')

        remaining = order.remaining_amount
        if amount > remaining:
            raise ValueError(
                f'مبلغ وارد شده ({amount:,.0f} تومان) از باقی‌مانده سفارش ({remaining:,.0f} تومان) بیشتر است'
            )

        account_id = request.POST.get('account')
        account = PaymentAccount.objects.filter(id=account_id).first() if account_id else None

        payment = Payment.objects.create(
            order=order,
            amount=amount,
            method=request.POST.get('method', 'cash'),
            account=account,
            reference_number=request.POST.get('reference_number', '').strip(),
            notes=request.POST.get('notes', '').strip(),
            received_by=request.user,
        )
        order.update_payment_status()
        messages.success(request, f"پرداخت به مبلغ {payment.formatted_amount} تومان ثبت شد.")

    except (ValueError, InvalidOperation, TypeError) as e:
        messages.error(request, f"خطا در ثبت پرداخت: {e}")

    return redirect('reception:patient-detail', patient_id=order.patient.id)


@require_POST
@login_required
@group_required('Reception', 'Examiner')
def edit_payment(request, payment_id):
    payment = get_object_or_404(Payment, id=payment_id)
    order = payment.order

    if not is_manager(request.user):
        messages.error(request, "شما اجازه ویرایش تراکنش‌های مالی را ندارید.")
        return redirect('reception:patient-detail', patient_id=order.patient.id)

    try:
        new_amount = Decimal(request.POST.get('amount', '0'))
        if new_amount <= 0:
            raise ValueError('مبلغ پرداخت باید بزرگتر از صفر باشد')

        other_total = order.payments.exclude(id=payment.id).aggregate(
            total=Sum('amount'))['total'] or Decimal('0')
        if other_total + new_amount > order.total_price:
            raise ValueError('مجموع پرداخت‌ها از مبلغ کل سفارش بیشتر می‌شود')

        account_id = request.POST.get('account')
        payment.amount = new_amount
        payment.method = request.POST.get('method', payment.method)
        payment.account = PaymentAccount.objects.filter(id=account_id).first() if account_id else None
        payment.reference_number = request.POST.get('reference_number', '').strip()
        payment.notes = request.POST.get('notes', '').strip()
        payment.edited_by = request.user
        payment.save()

        order.update_payment_status()
        messages.success(request, "تراکنش با موفقیت ویرایش شد.")

    except (ValueError, InvalidOperation, TypeError) as e:
        messages.error(request, f"خطا در ویرایش پرداخت: {e}")

    return redirect('reception:patient-detail', patient_id=order.patient.id)


@require_POST
@login_required
@group_required('Reception', 'Examiner')
def delete_payment(request, payment_id):
    payment = get_object_or_404(Payment, id=payment_id)
    order = payment.order
    patient_id = order.patient.id

    if not is_manager(request.user):
        messages.error(request, "شما اجازه حذف تراکنش‌های مالی را ندارید.")
        return redirect('reception:patient-detail', patient_id=patient_id)

    payment.delete()
    order.update_payment_status()
    messages.success(request, "پرداخت حذف شد.")
    return redirect('reception:patient-detail', patient_id=patient_id)


@require_POST
@login_required
@group_required('Reception', 'Examiner')
def issue_order_invoice(request, order_id):
    order = get_object_or_404(Order.objects.select_related('patient'), id=order_id)
    if order.status == 'draft':
        messages.error(request, 'سفارش پیش‌نویس هنوز ثبت نهایی نشده؛ پرداخت و فاکتور ممکن نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)
    invoice, created = OrderInvoice.issue_for_order(order, request.user)

    if created:
        messages.success(request, f'فاکتور شماره {invoice.invoice_number} ثبت شد.')
    else:
        messages.info(request, f'این سفارش قبلا با شماره {invoice.invoice_number} فاکتور شده است.')

    return redirect('reception:patient-detail', patient_id=order.patient_id)


@login_required
@group_required('Reception', 'Examiner')
def print_order_invoice(request, order_id, print_type):
    allowed_types = {
        'receipt': 'reception/partials/invoices/_order_receipt_print.html',
        'services': 'reception/partials/invoices/_order_services_invoice_print.html',
        'visit': 'reception/partials/invoices/_order_visit_invoice_print.html',
    }

    template_name = allowed_types.get(print_type)
    if not template_name:
        messages.error(request, 'نوع چاپ فاکتور معتبر نیست.')
        return redirect('reception:dashboard')

    order = get_object_or_404(
        Order.objects
        .select_related('patient', 'examination', 'invoice')
        .prefetch_related('items__service', 'items__designs__design', 'payments'),
        id=order_id,
    )
    if order.status == 'draft':
        messages.error(request, 'سفارش پیش‌نویس هنوز ثبت نهایی نشده؛ پرداخت و فاکتور ممکن نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    invoice = getattr(order, 'invoice', None)
    if invoice is None:
        messages.error(request, 'ابتدا فاکتور را ثبت کنید.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    visit_fee = order.patient.visit_fees.filter(
        status__in=('paid', 'waived')).order_by('-paid_at').first()

    return render(request, template_name, {
        'order': order,
        'invoice': invoice,
        'print_type': print_type,
        'visit_fee': visit_fee,
    })


# =====================================================================
# قیمت
# =====================================================================

@login_required
def get_price_by_size(request):
    service_id = request.GET.get('service_id')
    size = request.GET.get('size')
    variant_id = request.GET.get('variant_id')

    if not service_id or size in (None, ''):
        return JsonResponse({'error': 'پارامترهای مورد نیاز ارسال نشده است.'}, status=400)

    try:
        foot_length = Decimal(str(size))
    except (InvalidOperation, ValueError, TypeError):
        return JsonResponse({'error': 'مقدار سایز نامعتبر است.'}, status=400)

    service = Services.objects.filter(id=service_id).first()
    if not service:
        return JsonResponse({'error': 'سرویس یافت نشد.'}, status=404)

    if not service.has_size:
        return JsonResponse({'error': 'این سرویس بر اساس سایز قیمت‌گذاری نمی‌شود.'}, status=400)

    variant = ServiceVariant.objects.filter(id=variant_id).first() if variant_id else None

    size_price = ServiceSizePrice.find_price(
        service=service, foot_length=foot_length, variant=variant)

    if not size_price:
        return JsonResponse({'error': f'قیمتی برای سایز {size} تعریف نشده است.'}, status=404)

    return JsonResponse({'price': float(size_price.price), 'cost': float(size_price.cost)})


@login_required
@group_required('Reception')
@require_POST
@transaction.atomic
def apply_suggested_price(request, item_id):
    item = get_object_or_404(
        OrderItem.objects.select_for_update(of=('self',)).select_related('order', 'service'),
        id=item_id,
    )
    order = item.order
    back = redirect('reception:patient-detail', patient_id=order.patient_id)

    if OrderInvoice.objects.filter(order=order).exists():
        messages.error(request, 'برای این سفارش فاکتور صادر شده و تغییر قیمت مجاز نیست.')
        return back
    if order.status in ('delivered', 'cancelled'):
        messages.error(request, 'تغییر قیمت این سفارش مجاز نیست.')
        return back

    price = item.suggested_size_price
    if price is None or price == item.price_at_order:
        messages.info(request, 'قیمت پیشنهادی متفاوتی وجود ندارد.')
        return back

    old = item.price_at_order
    old_discount = item.discount
    item.price_at_order = price
    breakdown = dict(item.pricing_breakdown or {})
    breakdown['unit_price_at_order'] = str(price)
    breakdown['final_total'] = str((price - item.discount) * item.quantity + item.designs_total_price)
    item.pricing_breakdown = breakdown
    item.save(update_fields=['price_at_order', 'pricing_breakdown', 'updated_at'])
    PriceChangeLog.objects.create(
        order=order, order_item=item, changed_by=request.user,
        change_type='price_changed', old_unit_price=old, new_unit_price=price,
        old_discount=old_discount, new_discount=old_discount,
        reason=request.POST.get('reason', '').strip() or 'اعمال قیمت پیشنهادی',
        pricing_breakdown=breakdown,
    )
    order.recalculate_total()
    order.update_payment_status()
    messages.success(request, f'قیمت از {old:,.0f} به {price:,.0f} تومان تغییر کرد.')
    return back
