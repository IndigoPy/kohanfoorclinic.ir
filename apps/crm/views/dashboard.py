from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.core.decorators import group_required

from ..selectors import build_dashboard

ACCESS_GROUPS = ('Reception', 'Examiner')


@login_required
@group_required(*ACCESS_GROUPS)
def crm_dashboard(request):
    return render(request, 'crm/dashboard.html', build_dashboard(request.user))