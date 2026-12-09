# apps/workshop/views/actions.py

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from apps.reception.models import OrderItem,Order
from apps.workshop.exceptions import WorkshopWorkflowError
from apps.workshop.services.workflow import WorkshopWorkflowService
from django.views.decorators.http import require_POST
from apps.core.decorators import group_required, user_in_groups

from django.shortcuts import resolve_url
from django.utils.http import url_has_allowed_host_and_scheme

import jdatetime
from apps.reception.utils import standardize_persian_date
from django.http import HttpResponseForbidden


WORKSHOP_ONLY = ('Workshop',)
RECEPTION_AND_WORKSHOP = ('Workshop', 'Reception')

def _require_post(request):
    return request.method == "POST"

def _get_description(request, default=""):
    return request.POST.get("description") or default


def _handle_workflow_action(request, item_id, service_method_name, success_message,
                            default_description="", allowed_groups=WORKSHOP_ONLY):
    if not _require_post(request):
        return HttpResponseNotAllowed(["POST"])
    if not user_in_groups(request.user, *allowed_groups):
        return HttpResponseForbidden('Permission denied')

    item = get_object_or_404(
        OrderItem.objects.select_related("order"),
        pk=item_id,
    )

    service = WorkshopWorkflowService(user=request.user)
    service_method = getattr(service, service_method_name)
    description = _get_description(request, default=default_description)

    try:
        service_method(item=item, description=description)
        messages.success(request, success_message)

    except WorkshopWorkflowError as exc:
        messages.error(request, str(exc))

    return redirect(_get_next_url(request, item))


@login_required
def send_to_workshop_queue(request, item_id, allowed_groups=RECEPTION_AND_WORKSHOP):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="send_to_workshop_queue",
        success_message="آیتم به صف کارگاه منتقل شد.",
        default_description="انتقال آیتم به صف کارگاه",
        allowed_groups=RECEPTION_AND_WORKSHOP
    )

@login_required
@group_required('Reception')
@require_POST
def send_order_to_workshop_queue(request, order_id):
    order = get_object_or_404(Order.objects.select_related('patient'), id=order_id)
    
    if order.status == 'draft':
        messages.error(request, 'این سفارش هنوز ثبت نهایی نشده و قابل ارسال نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)
    
    items = order.items.filter(send_to='workshop', status='pending')

    if not items.exists():
        messages.warning(request, 'قلمی برای ارسال به کارگاه در این سفارش یافت نشد.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    service = WorkshopWorkflowService(user=request.user)
    sent_count = 0

    for item in items:
        try:
            service.send_to_workshop_queue(
                item=item,
                description='ارسال از پذیرش به صف کارگاه',
            )
            sent_count += 1
        except WorkshopWorkflowError as exc:
            messages.error(request, f'خطا در ارسال قلم «{item.service.name}»: {exc}')

    if sent_count:
        messages.success(request, f'{sent_count} قلم به صف کارگاه ارسال شد.')

    return redirect('reception:patient-detail', patient_id=order.patient_id)


@login_required
@group_required('Reception')
@require_POST
def send_order_to_supplier_registration(request, order_id):
    order = get_object_or_404(Order.objects.select_related('patient'), id=order_id)

    if order.status == 'draft':
        messages.error(request, 'این سفارش هنوز ثبت نهایی نشده و قابل ارسال نیست.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    items = order.items.filter(send_to='manufacturer', status='pending')

    if not items.exists():
        messages.warning(request, 'قلمی برای ثبت نزد تامین‌کننده در این سفارش یافت نشد.')
        return redirect('reception:patient-detail', patient_id=order.patient_id)

    service = WorkshopWorkflowService(user=request.user)
    sent_count = 0

    for item in items:
        try:
            service.register_supplier_order(
                item=item,
                description='ثبت از پذیرش برای تامین‌کننده',
            )
            sent_count += 1
        except WorkshopWorkflowError as exc:
            messages.error(request, f'خطا در ثبت قلم «{item.service.name}»: {exc}')

    if sent_count:
        messages.success(request, f'{sent_count} قلم برای تامین‌کننده ثبت شد.')

    return redirect('reception:patient-detail', patient_id=order.patient_id)

@login_required
def start_manufacturing(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="start_manufacturing",
        success_message="ساخت آیتم شروع شد.",
        default_description="شروع ساخت آیتم در کارگاه",
    )


@login_required
def register_supplier_order(request, item_id,allowed_groups=RECEPTION_AND_WORKSHOP):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="register_supplier_order",
        success_message="آیتم برای ثبت سفارش تولیدکننده علامت‌گذاری شد.",
        default_description="ثبت اولیه سفارش تولیدکننده",
        allowed_groups=RECEPTION_AND_WORKSHOP
    )


@login_required
def mark_sent_to_supplier(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="mark_sent_to_supplier",
        success_message="آیتم به وضعیت در انتظار تولیدکننده منتقل شد.",
        default_description="ارسال سفارش به تولیدکننده",
    )


@login_required
def mark_received_from_supplier(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="mark_received_from_supplier",
        success_message="دریافت آیتم از تولیدکننده ثبت شد.",
        default_description="دریافت آیتم از تولیدکننده",
    )


@login_required
def mark_ready_for_fitting(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="mark_ready_for_fitting",
        success_message="آیتم آماده پرو شد.",
        default_description="آماده‌سازی آیتم برای پرو",
    )


@login_required
def resume_manufacturing(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="resume_manufacturing",
        success_message="کار روی محصول دریافتی از تولیدکننده در کارگاه شروع شد.",
        default_description="ادامه تکمیل محصول دریافتی از تولیدکننده در کارگاه",
    )


@login_required
def send_to_qc(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="send_to_qc",
        success_message="آیتم به کنترل کیفیت ارسال شد.",
        default_description="ارسال آیتم به کنترل کیفیت",
    )


@login_required
def approve_qc(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="approve_qc",
        success_message="کنترل کیفیت آیتم تأیید شد.",
        default_description="تأیید کنترل کیفیت آیتم",
    )


@login_required
def mark_ready(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="mark_ready",
        success_message="آیتم آماده تحویل شد.",
        default_description="آماده تحویل شدن آیتم",
    )

@login_required
def mark_fitting_completed(request, item_id):
    return _handle_workflow_action(request, item_id, "mark_fitting_completed",
                                   "پرو انجام شد.", "ثبت انجام پرو")

@login_required
def request_revision(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="request_revision",
        success_message="قلم برای اصلاح برگشت داده شد.",
        default_description="",
    )
    
@login_required
def deliver_item(request, item_id):
    if not user_in_groups(request.user, *RECEPTION_AND_WORKSHOP):
        return HttpResponseForbidden('Permission denied')
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    
    item = get_object_or_404(
        OrderItem.objects.select_related("order"),
        pk=item_id,
    )

    raw_date = request.POST.get("delivery_date_input", "").strip()
    delivered_at = None

    if raw_date:
        try:
            clean_date = standardize_persian_date(raw_date)      # اعداد فارسی -> انگلیسی و / -> -
            normalized = clean_date.replace('-', '/')
            year, month, day = map(int, normalized.split('/'))
            delivered_at = jdatetime.date(year, month, day).togregorian()
        except Exception:
            messages.error(
                request,
                'فرمت تاریخ تحویل معتبر نیست. لطفاً به شکل ۱۴۰۴/۰۵/۱۰ وارد کنید یا خالی بگذارید.'
            )
            return redirect(_get_next_url(request, item))

    service = WorkshopWorkflowService(user=request.user)
    description = _get_description(request, default="تحویل آیتم به بیمار")

    try:
        service.deliver_item(item=item, description=description, delivered_at=delivered_at)
        messages.success(request, "تحویل آیتم ثبت شد.")
    except WorkshopWorkflowError as exc:
        messages.error(request, str(exc))

    return redirect(_get_next_url(request, item))


def _get_next_url(request, item):
    next_url = request.POST.get("next") or request.GET.get("next")

    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url

    referer = request.META.get("HTTP_REFERER")

    if referer and url_has_allowed_host_and_scheme(
        url=referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return referer

    if item.order.status == 'draft':
        return resolve_url("workshop:measurement-detail", order_id=item.order_id)
    return resolve_url("workshop:order-detail", order_id=item.order_id)

@login_required
@group_required('Workshop')
@require_POST
def bulk_send_to_qc(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    service = WorkshopWorkflowService(user=request.user)
    sent = skipped = 0
    eligible = order.items.filter(status__in=[
        'manufacturing', 'received_from_supplier',
        'ready_for_fitting', 'fitting_completed'])
    for item in eligible:
        try:
            service.send_to_qc(item=item, description='ارسال گروهی به کنترل کیفیت')
            sent += 1
        except WorkshopWorkflowError:
            skipped += 1
    if sent:
        messages.success(request, f'{sent} قلم به کنترل کیفیت ارسال شد.')
    if skipped or not sent:
        messages.warning(request, f'{skipped} قلم قابل ارسال نبود.' if sent else 'قلم قابل ارسالی یافت نشد.')
    return redirect('workshop:order-detail', order_id=order.id)

@login_required
@require_POST
def cancel_item(request, item_id):
    return _handle_workflow_action(
        request=request,
        item_id=item_id,
        service_method_name="cancel_item",
        success_message=(
            "قلم لغو شد و از مبلغ سفارش کم شد. "
            "لطفاً موضوع را به پذیرش اطلاع دهید تا با بیمار هماهنگ کنند."
        ),
        default_description="",
        allowed_groups=WORKSHOP_ONLY,
    )