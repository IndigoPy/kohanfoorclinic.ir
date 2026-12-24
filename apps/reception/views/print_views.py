# reception/views/print_views.py
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.decorators import group_required

from ..models import Order, Patient, PrintSettings, VisitFee
from ..utils import to_persian_date_str

TEMPLATES = {
    'receipt': 'reception/partials/invoices/_order_receipt_print.html',
    'services': 'reception/partials/invoices/_order_services_invoice_print.html',
}


def _money(value):
    return f'{int(value):,}'


@login_required
@group_required('Reception', 'Examiner')
def print_order_invoice(request, order_id, print_type):
    order = get_object_or_404(
        Order.objects.select_related('patient', 'invoice')
        .prefetch_related('items__service', 'items__designs__design'),
        id=order_id,
    )
    # گواهی ویزیت به سفارش و فاکتور وابسته نیست
    if print_type == 'visit':
        return redirect('reception:print-visit', patient_id=order.patient_id)

    back = redirect('reception:patient-detail', patient_id=order.patient_id)
    template = TEMPLATES.get(print_type)
    if not template:
        messages.error(request, 'نوع چاپ فاکتور معتبر نیست.')
        return back
    invoice = getattr(order, 'invoice', None)
    if order.status == 'draft' or invoice is None:
        messages.error(request, 'ابتدا سفارش را ثبت نهایی و فاکتور را صادر کنید.')
        return back

    rows = []
    for item in order.items.all():
        if item.status == 'cancelled':
            continue
        designs = list(item.designs.all())
        unit = item.price_at_order + sum(d.price_at_order for d in designs)
        rows.append({
            'name': item.service.name,
            'designs': '، '.join(d.design.name for d in designs),
            'quantity': item.quantity,
            'unit': _money(unit),
            'discount': _money(item.discount) if item.discount else '',
            'total': _money(item.item_total),
        })

    return render(request, template, {
        'order': order,
        'invoice': invoice,
        'rows': rows,
        'has_discount': any(r['discount'] for r in rows),
        'order_discount': _money(order.discount) if order.discount else '',
        'issued_date': to_persian_date_str(invoice.issued_at),
        'settings': PrintSettings.load(),
    })


@login_required
@group_required('Reception', 'Examiner')
def print_visit_certificate(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)
    visits = list(
        VisitFee.objects.filter(patient=patient, status__in=('paid', 'waived'))
        .order_by('-paid_at'))
    for v in visits:
        v.date_fa = to_persian_date_str(v.paid_at)

    ids = set(request.GET.getlist('visit'))
    if ids:
        selected = [v for v in visits if str(v.id) in ids]
    else:
        selected = visits[:1]          # پیش‌فرض: آخرین ویزیت

    return render(request, 'reception/partials/invoices/_order_visit_invoice_print.html', {
        'patient': patient,
        'visits': visits,
        'selected_ids': [v.id for v in selected],
        'dates': [v.date_fa for v in reversed(selected)],
        'today': to_persian_date_str(timezone.now()),
    })
