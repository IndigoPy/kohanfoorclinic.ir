# reception/views/examination_views
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import group_required
from apps.reception.models.visit import VisitFee

from ..models import (
    Patient, Examination, Services, Design, Exercises,
    Observation, ServicesCategory, ServiceDynamicField,
)
from ..utils import parse_jalali_datetime, to_persian_date_str
from apps.crm.services import log_event   # بالای فایل
from decimal import Decimal, InvalidOperation
from ..utils import normalize_digits
from ..models import ServiceDefaultDesign
from apps.crm.followups import sync_next_exam_followup

# =====================================================================
# توابع کمکی
# =====================================================================


def _resolve_ids(raw_values, model):
    """
    لیست مقادیر ارسالی (id عددی یا نام جدید) را به لیست id تبدیل می‌کند.
    مقدار غیرعددی یعنی تگ جدید که باید ساخته شود.
    """
    ids = []
    for value in raw_values:
        value = str(value).strip()
        if not value:
            continue
        if value.isdigit():
            ids.append(int(value))
        else:
            obj, _ = model.objects.get_or_create(name=value)
            ids.append(obj.id)
    return ids


def _save_observations(request, exam):
    """ذخیره مشاهدات (یکپارچه یا تفکیک‌شده چپ/راست)."""
    separated = request.POST.get('is_separated_observations') == 'on'
    exam.is_separated_observations = separated

    if not separated:
        ids = _resolve_ids(request.POST.getlist('observations'), Observation)
        exam.observations.set(Observation.objects.filter(id__in=ids))
        exam.observations_left.clear()
        exam.observations_right.clear()
    else:
        left = _resolve_ids(request.POST.getlist(
            'observations_left'), Observation)
        right = _resolve_ids(request.POST.getlist(
            'observations_right'), Observation)
        exam.observations_left.set(Observation.objects.filter(id__in=left))
        exam.observations_right.set(Observation.objects.filter(id__in=right))
        exam.observations.clear()


def _save_exercises(request, exam):
    ids = _resolve_ids(request.POST.getlist('exercises'), Exercises)
    exam.exercises.set(Exercises.objects.filter(id__in=ids))


def _safe_quantity(raw):
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


def _design_entry(request, raw_cat, entry):
    """طراحی‌های یک سرویس (مشترک یا جدا برای چپ و راست) را داخل entry می‌نویسد."""
    separated = request.POST.get(f"is_separated_{raw_cat}") == 'on'
    entry['is_separated'] = separated

    def fill(post_key, ids_key, names_key):
        ids = _resolve_ids(request.POST.getlist(post_key), Design)
        if ids:
            entry[ids_key] = ids
            entry[names_key] = [
                d.name for d in Design.objects.filter(id__in=ids)]

    if not separated:
        fill(f"designs_{raw_cat}", "designs", "design_names")
    else:
        fill(f"designs_{raw_cat}_left", "designs_left", "design_names_left")
        fill(f"designs_{raw_cat}_right", "designs_right", "design_names_right")


def _build_prescription(request):
    """از فیلدهای quantity_* فرم، دیکشنری تجویز خدمات (JSON) را می‌سازد."""
    prescription = {}

    for key in request.POST:
        if not key.startswith('quantity_'):
            continue

        raw_cat = key.replace('quantity_', '', 1)
        entry = {"quantity": _safe_quantity(request.POST.get(key, 1))}
        json_key = raw_cat

        type_value = request.POST.get(f"type_{raw_cat}")
        if type_value:
            entry["type_id"] = type_value
            try:
                service = Services.objects.get(id=int(type_value))
                entry["type_name"] = service.name
                json_key = service.name
            except (ValueError, Services.DoesNotExist):
                entry["type_name"] = "سرویس نامشخص"
                json_key = f"سرویس_نامشخص_{raw_cat}"

        _design_entry(request, raw_cat, entry)

        prefix = f"dyn_{raw_cat}_"
        dynamic = {
            k[len(prefix):]: v
            for k, v in request.POST.items()
            if k.startswith(prefix) and v
        }
        if dynamic:
            entry["dynamic_fields"] = dynamic

        prescription[json_key] = entry

    return prescription


def _form_context():
    """داده‌های پایه‌ی فرم معاینه (مشترک بین ایجاد و ویرایش)."""
    designs = []
    for d in Design.objects.prefetch_related('services').order_by('priority', 'name'):
        designs.append({
            "id": d.id, "name": d.name, "kind": d.kind,
            "has_coefficient": d.has_coefficient, "coefficient_unit": d.coefficient_unit,
            "default_coefficient": float(d.default_coefficient),
            "service_ids": [s.id for s in d.services.all()],
        })



    return {
        "category": list(ServicesCategory.objects.values("id", "name")),
        "services": list(Services.objects.values("id", "name", "category_id")),
        "dynamic_fields": list(ServiceDynamicField.objects.values(
            "id", "service_id", "name", "label", "field_type",
            "is_required", "dropdown_options", "default_value")),
        "service_defaults": _service_defaults(),
        "designs_data": designs,
        "observations": list(Observation.objects.values("id", "name")),
        "exercises": list(Exercises.objects.values("id", "name")),
    }


def _parse_coef(raw):
    try:
        v = Decimal(normalize_digits(raw or '').replace('٫', '.').strip())
    except InvalidOperation:
        return None
    return v if v > 0 else None


def _parse_next_visit(request):
    raw = normalize_digits(request.POST.get('next_visit_months', '')).strip()
    return int(raw) if raw in ('3', '4', '6', '8', '12') else None


def _design_entry(request, raw_cat, entry):
    separated = request.POST.get(f"is_separated_{raw_cat}") == 'on'
    entry['is_separated'] = separated
    coefs = {}

    def fill(side_key, post_key, ids_key, names_key):
        ids = _resolve_ids(request.POST.getlist(post_key), Design)
        if not ids:
            return
        names, side_coefs = [], {}
        for d in Design.objects.filter(id__in=ids):
            if d.has_coefficient:
                coef = _parse_coef(request.POST.get(f"coef_{raw_cat}_{side_key}_{d.id}")) \
                    or d.default_coefficient
                side_coefs[str(d.id)] = str(coef)
                names.append(
                    f"{d.name} ×{coef.normalize():f} {d.coefficient_unit}".strip())
            else:
                names.append(d.name)
        entry[ids_key], entry[names_key] = ids, names
        if side_coefs:
            coefs[side_key] = side_coefs

    if not separated:
        fill('both', f"designs_{raw_cat}", "designs", "design_names")
    else:
        fill('left', f"designs_{raw_cat}_left",
             "designs_left", "design_names_left")
        fill('right', f"designs_{raw_cat}_right",
             "designs_right", "design_names_right")
    if coefs:
        entry['design_coefs'] = coefs


def _service_defaults():
    out = {}
    for r in ServiceDefaultDesign.objects.all():
        out.setdefault(str(r.service_id), {'designs': []})['designs'].append({
            'design_id': r.design_id, 'side': r.side or '',
            'coefficient': float(r.coefficient) if r.coefficient is not None else None})
    return out
# =====================================================================
# ایجاد معاینه
# =====================================================================


@login_required
@group_required('Reception')
def create_examination(request, patient_id):
    patient = get_object_or_404(Patient, id=patient_id)

    if request.method == 'POST':
        # --- تاریخ معاینه ---
        exam_date = timezone.now()
        raw_exam_date = request.POST.get('exam_date', '').strip()
        if raw_exam_date:
            exam_date = parse_jalali_datetime(raw_exam_date)
            if exam_date is None:
                messages.error(request, 'فرمت تاریخ معاینه معتبر نیست.')
                return redirect(request.path)

        is_separated_obs = request.POST.get(
            'is_separated_observations') == 'on'

        examination = Examination.objects.create(
            patient=patient,
            doctor_name=request.user.get_full_name(),
            chief_complaint=request.POST.get('chief_complaint', '').strip(),
            notes=request.POST.get('notes', '').strip(),
            exam_date=exam_date,
            is_separated_observations=is_separated_obs,
            next_visit_months=_parse_next_visit(request)
        )

        _save_observations(request, examination)
        _save_exercises(request, examination)

        prescription = _build_prescription(request)
        if prescription:
            examination.prescription_services = prescription
            examination.save(
                update_fields=["prescription_services", "updated_at"])
        sync_next_exam_followup(examination, request.user)
        patient.stage = "examined"
        patient.save(update_fields=["stage", "updated_at"])

        
        messages.success(request, "معاینه با موفقیت ثبت شد")
        return redirect("reception:patient-detail", patient_id=patient.id)

    # ---------- GET ----------
    state, _ = VisitFee.status_for(patient)

    context = {
        "patient": patient,
        "current_persian_date": to_persian_date_str(timezone.now()),
        'visit_state': state,
        **_form_context(),
    }
    return render(request, "reception/examination.html", context)


# =====================================================================
# ویرایش معاینه
# =====================================================================

@login_required
@group_required('Reception')
def edit_examination(request, exam_id):
    exam = get_object_or_404(Examination, id=exam_id)

    if request.method == 'POST':
        # --- تاریخ معاینه ---
        raw_exam_date = request.POST.get('exam_date', '').strip()
        if raw_exam_date:
            parsed = parse_jalali_datetime(raw_exam_date)
            if parsed is None:
                messages.error(request, 'فرمت تاریخ معاینه معتبر نیست.')
                return redirect(request.path)
            exam.exam_date = parsed

        exam.notes = request.POST.get('notes', '').strip()
        exam.chief_complaint = request.POST.get('chief_complaint', '').strip()

        # is_separated_observations را هم روی exam می‌گذارد
        _save_observations(request, exam)
        _save_exercises(request, exam)

        exam.prescription_services = _build_prescription(request)
        exam.next_visit_months = _parse_next_visit(request)
        sync_next_exam_followup(exam, request.user)
        exam.save()

        messages.success(request, 'معاینه با موفقیت ویرایش شد.')
        return redirect('reception:patient-detail', patient_id=exam.patient_id)

    # ---------- GET ----------
    ps = exam.prescription_services
    if isinstance(ps, str):
        try:
            ps = json.loads(ps) if ps else {}
        except (json.JSONDecodeError, ValueError):
            ps = {}
    elif ps is None:
        ps = {}

    persian_date = to_persian_date_str(exam.exam_date)

    context = {
        'exam': exam,
        'patient': exam.patient,
        'selected_observations': list(exam.observations.values_list('id', flat=True)),
        'selected_observations_left': list(exam.observations_left.values_list('id', flat=True)),
        'selected_observations_right': list(exam.observations_right.values_list('id', flat=True)),
        'selected_exercises': list(exam.exercises.values_list('id', flat=True)),
        'prescription_data': json.dumps(ps, ensure_ascii=False),
        'persian_exam_date': persian_date,
        'current_persian_date': persian_date,
        'exam.next_visit_months': exam.next_visit_months
        **_form_context(),
    }
    return render(request, 'reception/examination.html', context)


# =====================================================================
# حذف معاینه (فقط POST)
# =====================================================================

@login_required
@group_required('Reception')
@require_POST
def delete_examination(request, exam_id):
    exam = get_object_or_404(Examination, id=exam_id)
    patient_id = exam.patient_id
    log_event(event_type='exam_deleted', patient=exam.patient, user=request.user,
              description=f'معاینه {to_persian_date_str(exam.exam_date)} حذف شد')
    exam.delete()
    messages.success(request, 'معاینه با موفقیت حذف شد.')
    return redirect('reception:patient-detail', patient_id=patient_id)
