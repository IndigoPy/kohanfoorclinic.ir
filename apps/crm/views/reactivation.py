import csv

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models import Patient
from apps.reception.utils import to_persian_date_str

from .. import followups as fu_service
from .. import reactivation
from ..followups import FollowUpError, assignable_users
from ..models import FOLLOWUP_REASONS, FollowUp, PatientTag
from .followup import _parse_due

ACCESS_GROUPS = ('Reception', 'Examiner')
DAY_PRESETS = ((90, '۳ ماه'), (180, '۶ ماه'), (365, 'یک سال'), (730, 'دو سال'))
BULK_LIMIT = 200


@login_required
@group_required(*ACCESS_GROUPS)
def reactivation_list(request):
    raw = request.GET.get('days', '')
    days = int(raw) if raw.isdigit() and 30 <= int(raw) <= 1095 else 180
    segment = request.GET.get('segment', 'delivered')
    if segment not in reactivation.SEGMENTS:
        segment = 'delivered'
    raw_tag = request.GET.get('tag', '')
    tag_id = int(raw_tag) if raw_tag.isdigit() else None

    rows = reactivation.lapsed_patients(days, segment, tag_id)
    for p in rows:
        p.last_visit_j = to_persian_date_str(p.last_visit)

    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="reactivation.csv"'
        resp.write('\ufeff')
        w = csv.writer(resp)
        w.writerow(['مراجع', 'شماره پرونده', 'تلفن', 'آخرین مراجعه', 'روز از آخرین مراجعه',
                    'تحویل گرفته', 'برچسب‌ها'])
        for p in rows:
            w.writerow([p.full_name, p.case_number, p.phone, p.last_visit_j, p.idle_days,
                        'بله' if p.has_delivered else 'خیر',
                        '، '.join(a.tag.name for a in p.crm_tags.all())])
        return resp

    page_obj = Paginator(rows, 25).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'crm/reactivation.html', {
        'page_obj': page_obj, 'total': len(rows),
        'days': days, 'segment': segment, 'tag_id': tag_id,
        'segments': reactivation.SEGMENTS.items(), 'day_presets': DAY_PRESETS,
        'tags': PatientTag.objects.filter(is_active=True),
        'users': assignable_users(), 'reasons': list(FOLLOWUP_REASONS.items()),
        'qs': params.urlencode(),
    })


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def reactivation_bulk_followup(request):
    ids = [int(i) for i in request.POST.getlist('patient_ids') if i.isdigit()][:BULK_LIMIT]
    if not ids:
        return JsonResponse({'ok': False, 'error': 'هیچ مراجعی انتخاب نشده است.'}, status=400)

    reason = request.POST.get('reason') or 'reactivation'
    try:
        due = _parse_due(request.POST)
        if due is None:
            raise FollowUpError('سررسید را مشخص کنید.')
        assigned = None
        if request.POST.get('assigned_to'):
            assigned = assignable_users().filter(pk=request.POST['assigned_to']).first()
            if assigned is None:
                raise FollowUpError('مسئول انتخاب‌شده معتبر نیست.')

        created = skipped = 0
        with transaction.atomic():
            has_open = set(FollowUp.objects.filter(patient_id__in=ids, status=FollowUp.STATUS_OPEN)
                           .values_list('patient_id', flat=True))
            for patient in Patient.objects.filter(pk__in=ids, is_active=True):
                if patient.pk in has_open:
                    skipped += 1
                    continue
                fu_service.create_followup(
                    reason=reason, due_date=due, patient=patient, user=request.user,
                    description=request.POST.get('description', ''), assigned_to=assigned)
                created += 1
    except FollowUpError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    return JsonResponse({'ok': True, 'created': created, 'skipped': skipped})