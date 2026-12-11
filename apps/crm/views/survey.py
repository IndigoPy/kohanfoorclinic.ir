# بدون ورود به سیستم
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .. import surveys


@never_cache
@require_http_methods(['GET', 'POST'])
def survey_page(request, token):
    invite = surveys.get_invite(token)
    ctx = {'token': token, 'name': invite.patient.first_name if invite else '', 'error': ''}

    if request.method == 'POST' and invite is not None:
        try:
            surveys.submit(token, request.POST.get('score'), request.POST.get('comment'))
        except surveys.SurveyError as exc:
            if exc.code == 'invalid':
                ctx.update(state='ok', error=str(exc))
                return render(request, 'crm/survey.html', ctx)
            ctx['state'] = {'not_found': 'invalid'}.get(exc.code, exc.code)
        else:
            ctx['state'] = 'thanks'
        return render(request, 'crm/survey.html', ctx)

    ctx['state'] = surveys.invite_state(invite)
    return render(request, 'crm/survey.html', ctx)