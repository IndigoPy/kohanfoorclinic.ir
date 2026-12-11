# apps/crm/followup_views.py
import logging
from datetime import timedelta
from .. import surveys
import jdatetime
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models import Patient
from apps.reception.utils import normalize_digits
from .. import followups as fu_service
from .. import rules
from ..followups import FollowUpError, assignable_users
from ..models import FOLLOWUP_REASONS, FollowUp, PatientEvent
logger = logging.getLogger(__name__)
ACCESS_GROUPS = ('Reception', 'Examiner')
PAGE_SIZE = 25
SCOPES = ('due', 'week', 'open', 'done')


def _err(msg, status=400):
    return JsonResponse({'ok': False, 'error': msg}, status=status)


def _parse_due(post, prefix=''):
    """سررسید را از due_date (شمسی) یا due_in_days می‌خواند. خالی -> None، نامعتبر -> FollowUpError."""
    raw = normalize_digits(post.get(prefix + 'due_date', '')).strip()
    days = normalize_digits(post.get(prefix + 'due_in_days', '')).strip()
    if raw:
        try:
            y, m, d = map(int, raw.replace('-', '/').split('/'))
            return jdatetime.date(y, m, d).togregorian()
        except (ValueError, TypeError):
            raise FollowUpError('تاریخ معتبر نیست (مثال: 1405/04/30).')
    if days != '':
        try:
            n = int(days)
        except ValueError:
            raise FollowUpError('تعداد روز معتبر نیست.')
        if not 0 <= n <= 730:
            raise FollowUpError('تعداد روز معتبر نیست.')
        return timezone.localdate() + timedelta(days=n)
    return None


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def followup_create(request):
    patient = Patient.objects.filter(pk=request.POST.get('patient_id') or 0).first()
    if patient is None:
        return _err('مراجع را انتخاب کنید.')
    try:
        due = _parse_due(request.POST)
        if due is None:
            raise FollowUpError('سررسید را مشخص کنید.')
        if due < timezone.localdate():
            raise FollowUpError('سررسید نباید گذشته باشد.')

        assigned = None
        assigned_id = request.POST.get('assigned_to', '')
        if assigned_id:
            assigned = assignable_users().filter(pk=assigned_id).first()
            if assigned is None:
                raise FollowUpError('مسئول انتخاب‌شده معتبر نیست.')

        fu = fu_service.create_followup(
            reason=request.POST.get('reason', ''), due_date=due, patient=patient,
            user=request.user, description=request.POST.get('description', ''),
            assigned_to=assigned,
            priority=FollowUp.PRIORITY_HIGH if request.POST.get('priority') == 'high'
            else FollowUp.PRIORITY_NORMAL)
    except FollowUpError as exc:
        return _err(str(exc))
    return JsonResponse({'ok': True, 'id': fu.pk})


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def followup_action(request, pk, action):
    try:
        if action == 'complete':
            next_due = _parse_due(request.POST, 'next_')
            satisfaction = None
            if request.POST.get('score'):
                satisfaction = {
                    'score': request.POST.get('score'),
                    'channel': request.POST.get('channel', ''),
                    'comment': request.POST.get('score_comment', ''),
                }
            fu_service.complete_followup(
                pk, user=request.user, result_note=request.POST.get('result_note', ''),
                next_due=next_due, next_reason=request.POST.get('next_reason', ''),
                satisfaction=satisfaction)
        elif action == 'snooze':
            new_due = _parse_due(request.POST)
            if new_due is None:
                raise FollowUpError('تاریخ جدید را مشخص کنید.')
            fu_service.snooze_followup(pk, user=request.user, new_due=new_due)
        elif action == 'cancel':
            fu_service.cancel_followup(pk, user=request.user, note=request.POST.get('note', ''))
        elif action == 'survey':
            fu = FollowUp.objects.select_related('patient').filter(pk=pk).first()
            if fu is None:
                raise FollowUpError('این پیگیری پیدا نشد.')
            surveys.send_invite(fu, user=request.user)
        else:
            return _err('عملیات نامعتبر است.', 404)
    except FollowUpError as exc:
        return _err(str(exc))
    return JsonResponse({'ok': True})


@login_required
@group_required(*ACCESS_GROUPS)
def patient_followups(request, patient_id):
    qs = (FollowUp.objects.filter(patient_id=patient_id, status=FollowUp.STATUS_OPEN)
          .select_related('assigned_to', 'created_by'))
    html = render_to_string('crm/partials/followup_items.html',
                            {'followups': qs, 'show_patient': False}, request=request)
    return JsonResponse({'html': html, 'count': qs.count()})


def _qs(request, drop):
    params = request.GET.copy()
    for k in drop:
        params.pop(k, None)
    return params.urlencode()


@login_required
@group_required(*ACCESS_GROUPS)
def followup_list(request):
    # قوانین خودکار: ایدمپوتنت است؛ حداکثر هر ۳۰ دقیقه یک بار هنگام باز شدن کارتابل
    if rules.master_enabled() and cache.add('crm_auto_rules_lock', 1, 1800):
        try:
            rules.run_all()
        except Exception:
            logger.exception('crm auto rules failed')

    today = timezone.localdate()
    scope = request.GET.get('scope', 'due')
    if scope not in SCOPES:
        scope = 'due'
    assignee = request.GET.get('assignee', 'all')
    reason = request.GET.get('reason', '')
    q = normalize_digits(request.GET.get('q', '')).strip()

    base = FollowUp.objects.select_related('patient', 'assigned_to', 'created_by', 'completed_by')
    if assignee == 'me':
        base = base.filter(assigned_to=request.user)
    elif assignee == 'none':
        base = base.filter(assigned_to__isnull=True)
    elif assignee.isdigit():
        base = base.filter(assigned_to_id=int(assignee))
    else:
        assignee = 'all'
    if reason in FOLLOWUP_REASONS:
        base = base.filter(reason=reason)
    else:
        reason = ''
    for term in q.split():
        base = base.filter(
            Q(patient__first_name__icontains=term) | Q(patient__last_name__icontains=term) |
            Q(patient__case_number__icontains=term) | Q(patient__phone__icontains=term) |
            Q(contact_name__icontains=term) | Q(contact_phone__icontains=term))

    open_qs = base.filter(status=FollowUp.STATUS_OPEN)
    counts = {
        'overdue': open_qs.filter(due_date__lt=today).count(),
        'due': open_qs.filter(due_date__lte=today).count(),
        'week': open_qs.filter(due_date__lte=today + timedelta(days=7)).count(),
        'open': open_qs.count(),
        'done': base.exclude(status=FollowUp.STATUS_OPEN).count(),
    }

    if scope == 'due':
        qs = open_qs.filter(due_date__lte=today)
    elif scope == 'week':
        qs = open_qs.filter(due_date__lte=today + timedelta(days=7))
    elif scope == 'open':
        qs = open_qs
    else:
        qs = base.exclude(status=FollowUp.STATUS_OPEN).order_by('-completed_at', '-id')

    page_obj = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    return render(request, 'crm/followup_list.html', {
        'page_obj': page_obj, 'followups': page_obj, 'show_patient': True,
        'scope': scope, 'assignee': assignee, 'reason': reason, 'q': q,
        'counts': counts, 'reasons': list(FOLLOWUP_REASONS.items()),
        'users': assignable_users(),
        'review_count': PatientEvent.objects.filter(needs_review=True).count(),
        'qs_no_scope': _qs(request, ['scope', 'page']),
        'qs_no_page': _qs(request, ['page']),
    })
