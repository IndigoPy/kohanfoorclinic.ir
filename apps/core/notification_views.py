from datetime import timedelta

import jdatetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from apps.core.notifications import unread_counts
from apps.core.templatetags.persian_date import JALALI_MONTHS
from apps.reception.models import Notification, NotificationPreference
from apps.reception.utils import normalize_digits

PAGE_SIZE = 20
_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


# ───────── ابزارها ─────────

def _is_ajax(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _mine(request):
    return Notification.objects.filter(user_id=request.user.id)


def _safe_redirect_target(request, candidate):
    if candidate and url_has_allowed_host_and_scheme(
        url=candidate, allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return None


def _back(request):
    return _safe_redirect_target(request, request.META.get('HTTP_REFERER')) or 'main-dashboard'


def _qs(request, drop):
    params = request.GET.copy()
    for k in drop:
        params.pop(k, None)
    return params.urlencode()


def _filtered(request):
    qs = _mine(request)

    category = request.GET.get('category', 'all')
    if category in Notification.CATEGORY_META:
        qs = qs.filter(category=category)
    else:
        category = 'all'

    status = request.GET.get('status', 'all')
    if status == 'unread':
        qs = qs.filter(is_read=False)
    elif status == 'read':
        qs = qs.filter(is_read=True)
    else:
        status = 'all'

    q = normalize_digits(request.GET.get('q', '')).strip()
    for term in q.split():
        qs = qs.filter(Q(title__icontains=term) | Q(message__icontains=term))

    return qs.order_by('-created_at', '-id'), category, status, q


def _group_by_day(items):
    today = timezone.localdate()
    groups = []
    for n in items:
        d = timezone.localtime(n.created_at).date()
        if d == today:
            label = 'امروز'
        elif d == today - timedelta(days=1):
            label = 'دیروز'
        else:
            j = jdatetime.date.fromgregorian(date=d)
            label = f'{j.day} {JALALI_MONTHS[j.month - 1]} {j.year}'.translate(_FA)
        if groups and groups[-1]['label'] == label:
            groups[-1]['items'].append(n)
        else:
            groups.append({'label': label, 'items': [n]})
    return groups


def _done(request, payload=None, message=None):
    """AJAX → JSON با شمارنده‌های تازه؛ غیر AJAX → برگشت به صفحه‌ی قبل."""
    if _is_ajax(request):
        return JsonResponse({'ok': True, 'counts': unread_counts(request.user.id), **(payload or {})})
    if message:
        messages.success(request, message)
    return redirect(_back(request))


# ───────── صفحه‌ها و APIهای خواندنی ─────────

@login_required
def notification_center(request):
    qs, category, status, q = _filtered(request)
    page_obj = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    return render(request, 'core/notifications.html', {
        'page_obj': page_obj,
        'groups': _group_by_day(page_obj),
        'category': category, 'status': status, 'q': q,
        'qs_no_cat': _qs(request, ['category', 'page']),
        'qs_no_page': _qs(request, ['page']),
    })


@login_required
@require_GET
def notification_panel(request):
    """HTML لیست پنل کناری (۱۵ اعلان اخیر، خوانده‌نشده‌ها اول)."""
    category = request.GET.get('category', 'all')
    qs = _mine(request)
    if category in Notification.CATEGORY_META:
        qs = qs.filter(category=category)
    items = list(qs.order_by('is_read', '-created_at', '-id')[:15])
    html = render_to_string('includes/notification_panel_items.html',
                            {'items': items}, request=request)
    return JsonResponse({'html': html, 'counts': unread_counts(request.user.id)})


@login_required
@require_GET
def notification_summary(request):
    latest = _mine(request).filter(is_read=False).order_by('-created_at', '-id').first()
    pref = NotificationPreference.objects.filter(user_id=request.user.id).first()
    return JsonResponse({
        'counts': unread_counts(request.user.id),
        'toast': pref.show_toast if pref else True,
        'latest': {'title': latest.title, 'message': latest.message,
                   'color': latest.level_color} if latest else None,
    })


# ───────── عملیات (POST) ─────────

@login_required
@require_POST
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, user_id=request.user.id)
    if not n.is_read:
        now = timezone.now()
        Notification.objects.filter(pk=n.pk).update(is_read=True, read_at=now, updated_at=now)
    return redirect(_safe_redirect_target(request, n.url) or _back(request))


@login_required
@require_POST
def notification_toggle(request, pk):
    n = get_object_or_404(Notification, pk=pk, user_id=request.user.id)
    new_state = not n.is_read
    now = timezone.now()
    Notification.objects.filter(pk=n.pk).update(
        is_read=new_state, read_at=now if new_state else None, updated_at=now)
    return _done(request, {'is_read': new_state})


@login_required
@require_POST
def notification_delete(request, pk):
    get_object_or_404(Notification, pk=pk, user_id=request.user.id).delete()
    return _done(request)


@login_required
@require_POST
def notifications_read_all(request):
    qs = _mine(request).filter(is_read=False)
    category = request.POST.get('category', 'all')
    if category in Notification.CATEGORY_META:
        qs = qs.filter(category=category)
    now = timezone.now()
    n = qs.update(is_read=True, read_at=now, updated_at=now)
    return _done(request, message=f'{n} اعلان خوانده شد.')


@login_required
@require_POST
def notifications_clear_read(request):
    qs = _mine(request).filter(is_read=True)
    category = request.POST.get('category', 'all')
    if category in Notification.CATEGORY_META:
        qs = qs.filter(category=category)
    n, _ = qs.delete()
    return _done(request, message=f'{n} اعلان خوانده‌شده حذف شد.')

@login_required
def notification_settings(request):
    if request.method == 'POST':
        muted = [k for k in Notification.CATEGORY_META
                 if request.POST.get(f'notify_{k}') != 'on']
        NotificationPreference.objects.update_or_create(
            user_id=request.user.id,
            defaults={'muted_categories': muted,
                      'show_toast': request.POST.get('show_toast') == 'on'})
        messages.success(request, 'تنظیمات اعلان‌ها ذخیره شد.')
        return redirect('notifications-settings')

    pref = (NotificationPreference.objects.filter(user_id=request.user.id).first()
            or NotificationPreference(user_id=request.user.id))
    rows = [{'key': k, 'label': label, 'icon': icon,
             'enabled': k not in (pref.muted_categories or [])}
            for k, (label, icon) in Notification.CATEGORY_META.items()]
    return render(request, 'core/notification_settings.html',
                  {'rows': rows, 'show_toast': pref.show_toast})