# apps/crm/review_views.py
"""صف «نیازمند تعیین تکلیف»: تماس/پیامک گوشی از شماره‌ای که به چند پرونده تعلق دارد."""
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.appointments.models import Appointment
from apps.core.decorators import group_required
from apps.reception.models import Patient

from ..builders import STAGE_FA
from ..models import PatientEvent

ACCESS_GROUPS = ('Reception', 'Examiner')
PAGE_SIZE = 20
NEAR_DAYS = 3


@login_required
@group_required(*ACCESS_GROUPS)
def review_queue(request):
    qs = PatientEvent.objects.filter(needs_review=True).order_by('-occurred_at', '-id')
    page_obj = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    events = list(page_obj)

    ids = {pid for e in events for pid in (e.data or {}).get('candidates', [])}
    patients = {p.pk: p for p in Patient.objects.filter(pk__in=ids)}
    appts = defaultdict(list)
    for a in Appointment.objects.filter(patient_id__in=ids):
        appts[a.patient_id].append(a)

    for e in events:
        ev_date = timezone.localtime(e.occurred_at).date()
        cands = []
        for pid in (e.data or {}).get('candidates', []):
            p = patients.get(pid)
            if not p:
                continue
            near = False
            for a in appts[pid]:
                try:
                    if a.date and abs((a.date.togregorian() - ev_date).days) <= NEAR_DAYS:
                        near = True
                        break
                except (AttributeError, ValueError):
                    continue
            cands.append({'patient': p, 'age': p.get_age(), 'near': near,
                          'stage': STAGE_FA.get(p.stage, p.stage)})
        cands.sort(key=lambda c: not c['near'])      # پرونده‌ای که نوبت نزدیک دارد اول
        e.cands = cands
        e.contact_name = (e.data or {}).get('contact_name', '')

    return render(request, 'crm/review_queue.html', {
        'events': events, 'page_obj': page_obj, 'total': page_obj.paginator.count,
    })


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def review_resolve(request, event_id):
    ev = get_object_or_404(PatientEvent, pk=event_id, needs_review=True)
    apply_all = request.POST.get('apply_all') == '1'
    ignore = request.POST.get('ignore') == '1'

    patient = None
    if not ignore:
        try:
            pid = int(request.POST.get('patient_id', ''))
        except ValueError:
            return JsonResponse({'ok': False, 'error': 'پرونده انتخاب نشده است.'}, status=400)
        if pid not in (ev.data or {}).get('candidates', []):
            return JsonResponse({'ok': False, 'error': 'این پرونده جزو گزینه‌های این شماره نیست.'}, status=400)
        patient = Patient.objects.filter(pk=pid).first()
        if patient is None:
            return JsonResponse({'ok': False, 'error': 'پرونده پیدا نشد.'}, status=400)

    targets = [ev]
    if apply_all and ev.contact_phone:
        targets = [e for e in PatientEvent.objects.filter(needs_review=True, contact_phone=ev.contact_phone)
                   if ignore or patient.pk in (e.data or {}).get('candidates', [])]

    for e in targets:
        data = dict(e.data or {})
        data['resolved_by'] = request.user.pk
        if ignore:
            data['ignored'] = True
        else:
            data['resolved'] = True
            e.patient = patient
        e.data = data
        e.needs_review = False
        e.save(update_fields=['patient', 'data', 'needs_review'])

    remaining = PatientEvent.objects.filter(needs_review=True).count()
    return JsonResponse({'ok': True, 'resolved': len(targets), 'remaining': remaining,
                         'ids': [e.pk for e in targets]})
