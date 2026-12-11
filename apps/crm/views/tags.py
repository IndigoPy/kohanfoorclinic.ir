from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models import Patient

from .. import tags
from ..models import PatientTag

ACCESS_GROUPS = ('Reception', 'Examiner')


@login_required
@group_required(*ACCESS_GROUPS)
@require_POST
def patient_tags_update(request, patient_id):
    patient = get_object_or_404(Patient, pk=patient_id)
    action = request.POST.get('action', '')
    try:
        if action == 'create':
            tag = tags.get_or_create_tag(request.POST.get('name'), request.POST.get('color'))
            tags.add_tag(patient, tag, request.user)
        elif action in ('add', 'remove'):
            raw = request.POST.get('tag_id', '')
            tag = PatientTag.objects.filter(pk=int(raw)).first() if raw.isdigit() else None
            if tag is None:
                raise tags.TagError('برچسب پیدا نشد.')
            if action == 'add':
                tags.add_tag(patient, tag, request.user)
            else:
                tags.remove_tag(patient, tag, request.user)
        else:
            raise tags.TagError('عملیات نامعتبر است.')
    except tags.TagError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    html = render_to_string('crm/partials/patient_tags.html',
                            tags.tag_context(patient), request=request)
    return JsonResponse({'ok': True, 'html': html})