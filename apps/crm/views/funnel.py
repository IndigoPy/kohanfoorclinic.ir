from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.core.decorators import group_required
from apps.reception.utils import to_persian_date_str

from .. import funnel
from ._range import resolve_range

ACCESS_GROUPS = ('Reception', 'Examiner')
PRESETS = (('۳۰ روز اخیر', 30), ('۹۰ روز اخیر', 90), ('۶ ماه اخیر', 180), ('یک سال اخیر', 365))


@login_required
@group_required(*ACCESS_GROUPS)
def funnel_view(request):
    d_from, d_to = resolve_range(request)
    context = funnel.build_funnel(d_from, d_to, request.GET.get('stuck', ''))
    context.update({
        'from_jalali': to_persian_date_str(d_from),
        'to_jalali': to_persian_date_str(d_to),
        'presets': PRESETS,
    })
    return render(request, 'crm/funnel.html', context)