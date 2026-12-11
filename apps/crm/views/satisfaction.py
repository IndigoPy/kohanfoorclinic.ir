import csv

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render

from apps.core.decorators import group_required
from apps.reception.utils import to_persian_date_str

from .. import satisfaction
from ._range import resolve_range

ACCESS_GROUPS = ('Reception', 'Examiner')
PRESETS = (('۳۰ روز اخیر', 30), ('۹۰ روز اخیر', 90), ('۶ ماه اخیر', 180),
           ('یک سال اخیر', 365), ('دو سال اخیر', 730))


@login_required
@group_required(*ACCESS_GROUPS)
def satisfaction_report(request):
    d_from, d_to = resolve_range(request, default_days=180)

    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="satisfaction.csv"'
        resp.write('\ufeff')
        w = csv.writer(resp)
        w.writerow(['تاریخ', 'مراجع', 'شماره پرونده', 'سفارش', 'نمره', 'کانال', 'نظر', 'ثبت‌کننده'])
        qs = (satisfaction.responses(d_from, d_to)
              .select_related('patient', 'created_by').order_by('-created_at'))
        for r in qs:
            w.writerow([to_persian_date_str(r.created_at), r.patient.full_name,
                        r.patient.case_number, r.order_id or '', r.score,
                        r.get_channel_display(), r.comment,
                        (r.created_by.get_full_name() or r.created_by.username) if r.created_by else ''])
        return resp

    data = satisfaction.build_report(d_from, d_to)
    data.update({'from_jalali': to_persian_date_str(d_from),
                 'to_jalali': to_persian_date_str(d_to), 'presets': PRESETS})
    return render(request, 'crm/satisfaction.html', data)