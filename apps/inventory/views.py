from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.utils import parse_jalali_date, to_persian_date_str

from . import services
from .models import Material, StockMovement
from .selectors import build_report

GROUPS = ('Warehouse', 'Examiner')


@login_required
@group_required(*GROUPS, 'Workshop')
def stock_list(request):
    q = request.GET.get('q', '').strip()
    kind = request.GET.get('kind', '')
    low = request.GET.get('low') == '1'
    qs = Material.objects.filter(is_active=True)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q))
    if kind:
        qs = qs.filter(kind=kind)
    if low:
        qs = qs.filter(min_stock__gt=0, quantity_on_hand__lte=F('min_stock'))
    value = qs.filter(quantity_on_hand__gt=0).aggregate(v=Sum(ExpressionWrapper(
        F('quantity_on_hand') * F('avg_cost'), output_field=DecimalField())))['v'] or Decimal('0')
    return render(request, 'inventory/stock_list.html', {
        'materials': qs, 'q': q, 'kind': kind, 'low': low, 'total_value': value,
        'kinds': Material.KIND_CHOICES,
        'low_count': Material.objects.filter(is_active=True, min_stock__gt=0,
                                             quantity_on_hand__lte=F('min_stock')).count(),
    })


@login_required
@group_required(*GROUPS, 'Workshop')
def material_detail(request, pk):
    material = get_object_or_404(Material, pk=pk)
    page = Paginator(material.movements.select_related('created_by', 'order_item__order', 'supplier'),
                     50).get_page(request.GET.get('page'))
    return render(request, 'inventory/material_detail.html', {'material': material, 'movements': page})


@login_required
@group_required(*GROUPS)
@require_POST
def adjust(request, pk):
    material = get_object_or_404(Material, pk=pk)
    counted = services.D(request.POST.get('counted', ''))
    if counted is None or counted < 0:
        messages.error(request, 'مقدار شمارش‌شده معتبر نیست.')
        return redirect('inventory:detail', pk=pk)
    cost = services.D(request.POST.get('unit_cost', ''))
    if counted > material.quantity_on_hand and material.avg_cost == 0 and not cost:
        messages.error(request, 'برای افزایش موجودی، قیمت واحد را هم وارد کن.')
        return redirect('inventory:detail', pk=pk)
    mv = services.adjust_to_count(material, counted, user=request.user, unit_cost=cost,
                                  note=request.POST.get('note', '')[:300])
    messages.success(request, 'موجودی اصلاح شد.' if mv else 'اختلافی وجود نداشت.')
    return redirect('inventory:detail', pk=pk)


@login_required
@group_required(*GROUPS)
@require_POST
def waste(request, pk):
    material = get_object_or_404(Material, pk=pk)
    qty = services.D(request.POST.get('qty', ''))
    if qty is None or qty <= 0:
        messages.error(request, 'مقدار ضایعات معتبر نیست.')
    else:
        try:
            services.post_movement(
                material=material, movement_type=StockMovement.WASTE, quantity=-qty,
                user=request.user, note=request.POST.get('note', '')[:300] or 'ضایعات')
            messages.success(request, 'ضایعات ثبت شد.')
        except services.InsufficientStockError as exc:
            messages.error(request, str(exc))
    return redirect('inventory:detail', pk=pk)


@login_required
@group_required(*GROUPS)
def report(request):
    today = timezone.localdate()
    date_from, date_to = today - timedelta(days=30), today
    raw_from, raw_to = request.GET.get('from', '').strip(), request.GET.get('to', '').strip()
    if raw_from or raw_to:
        pf = parse_jalali_date(raw_from) if raw_from else date_from
        pt = parse_jalali_date(raw_to) if raw_to else date_to
        if pf is None or pt is None:
            messages.error(request, 'فرمت تاریخ معتبر نیست (مثال: 1405/04/30).')
        elif pf > pt:
            messages.error(request, 'تاریخ شروع نمی‌تواند بعد از تاریخ پایان باشد.')
        else:
            date_from, date_to = pf, pt
    ctx = build_report(date_from, date_to)
    ctx.update(from_jalali=to_persian_date_str(date_from), to_jalali=to_persian_date_str(date_to))
    return render(request, 'inventory/report.html', ctx)