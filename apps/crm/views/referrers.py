import csv

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import render

from apps.core.decorators import group_required
from apps.reception.utils import to_persian_date_str

from .. import referrers
from ._range import resolve_range

ACCESS_GROUPS = ('Reception', 'Examiner')
PRESETS = (('۳۰ روز اخیر', 30), ('۹۰ روز اخیر', 90), ('۶ ماه اخیر', 180),
           ('یک سال اخیر', 365), ('دو سال اخیر', 730))


@login_required
@group_required(*ACCESS_GROUPS)
def referrer_list(request):
    d_from, d_to = resolve_range(request, default_days=180)
    data = referrers.referrer_table(d_from, d_to)

    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="referrers.csv"'
        resp.write('\ufeff')                      # برای نمایش درست فارسی در اکسل
        w = csv.writer(resp)
        w.writerow(['معرف', 'نوع', 'پرونده', 'سفارش', 'تحویل', 'نرخ سفارش ٪',
                    'فروش (تومان)', 'دریافتی (تومان)', 'میانگین هر سفارش‌دار'])
        for r in data['rows']:
            w.writerow([r['name'], r['category'], r['total'], r['ordered'], r['delivered'],
                        r['rate'], r['sales'], r['paid'], r['avg']])
        return resp

    data.update({
        'from_jalali': to_persian_date_str(d_from),
        'to_jalali': to_persian_date_str(d_to),
        'presets': PRESETS,
    })
    return render(request, 'crm/referrers.html', data)


@login_required
@group_required(*ACCESS_GROUPS)
def referrer_detail(request):
    kind = request.GET.get('kind', '')
    ident = request.GET.get('id', '')
    data = referrers.build_detail(kind, ident)
    if data is None:
        raise Http404
    page_obj = Paginator(data.pop('patients_qs'), 25).get_page(request.GET.get('page'))
    data.update({'page_obj': page_obj, 'kind': kind, 'ident': ident})
    return render(request, 'crm/referrer_detail.html', data)