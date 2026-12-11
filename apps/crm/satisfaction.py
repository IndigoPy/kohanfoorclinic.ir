# apps/crm/satisfaction.py
"""گزارش رضایت‌سنجی. فقط‌خواندنی."""
from collections import OrderedDict, defaultdict
from datetime import timedelta

import jdatetime
from django.db.models import Avg, Count
from django.utils import timezone

from apps.core.templatetags.persian_date import JALALI_MONTHS
from apps.reception.models import OrderItem

from .followups import LOW_SCORE
from .models import FollowUp, SatisfactionResponse, SurveyInvite

_FA = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def fmt_avg(v):
    return None if v is None else f'{v:.1f}'.replace('.', '٫').translate(_FA)


def responses(d_from, d_to):
    return SatisfactionResponse.objects.filter(created_at__date__range=(d_from, d_to))


def _by_service(qs):
    pairs = list(qs.filter(order__isnull=False).values_list('score', 'order_id'))
    if not pairs:
        return []
    names = defaultdict(set)
    for oid, name in (OrderItem.objects.filter(order_id__in={o for _, o in pairs})
                      .exclude(status='cancelled').values_list('order_id', 'service__name')):
        names[oid].add(name)
    acc = defaultdict(lambda: [0, 0])
    for score, oid in pairs:
        for name in names.get(oid, ()):
            acc[name][0] += score
            acc[name][1] += 1
    rows = [{'name': n, 'n': c, 'avg': s / c, 'avg_fa': fmt_avg(s / c)} for n, (s, c) in acc.items()]
    return sorted(rows, key=lambda r: (r['avg'], -r['n']))          # ضعیف‌ترین اول


def _trend(qs):
    buckets = OrderedDict()
    for created, score in qs.order_by('created_at').values_list('created_at', 'score'):
        j = jdatetime.date.fromgregorian(date=timezone.localtime(created).date())
        b = buckets.setdefault((j.year, j.month), [0, 0])
        b[0] += score
        b[1] += 1
    return [{'label': f'{JALALI_MONTHS[m - 1]} {str(y)[2:]}'.translate(_FA),
             'avg_fa': fmt_avg(s / c), 'n': c, 'pct': round(s / c / 5 * 100)}
            for (y, m), (s, c) in buckets.items()]


def build_report(d_from, d_to):
    qs = responses(d_from, d_to)
    agg = qs.aggregate(n=Count('pk'), avg=Avg('score'))
    n, avg = agg['n'], agg['avg']
    dist = dict(qs.values_list('score').annotate(c=Count('pk')))

    span = (d_to - d_from).days + 1
    prev_to = d_from - timedelta(days=1)
    prev_avg = responses(prev_to - timedelta(days=span - 1), prev_to).aggregate(a=Avg('score'))['a']
    delta = (avg - prev_avg) if (avg is not None and prev_avg is not None) else None

    closed = FollowUp.objects.filter(reason='satisfaction', completed_at__date__range=(d_from, d_to))
    done = closed.filter(status=FollowUp.STATUS_DONE).count()
    cancelled = closed.filter(status=FollowUp.STATUS_CANCELLED).count()
    scored = closed.filter(status=FollowUp.STATUS_DONE, satisfaction__isnull=False).count()
    total_closed = done + cancelled

    return {
        'n': n, 'avg': avg, 'avg_fa': fmt_avg(avg),
        'delta': delta, 'delta_fa': fmt_avg(abs(delta)) if delta is not None else None,
        'distribution': [{'score': s, 'count': dist.get(s, 0),
                          'pct': round(dist.get(s, 0) * 100 / n) if n else 0}
                         for s in (5, 4, 3, 2, 1)],
        'positive_pct': round(sum(dist.get(s, 0) for s in (4, 5)) * 100 / n) if n else None,
        'negative_pct': round(sum(dist.get(s, 0) for s in (1, 2)) * 100 / n) if n else None,
        'response_rate': round(scored * 100 / total_closed) if total_closed else None,
        'closed_total': total_closed, 'scored': scored,
        'open_count': FollowUp.objects.filter(reason='satisfaction',
                                              status=FollowUp.STATUS_OPEN).count(),
        'trend': _trend(qs),
        'by_service': _by_service(qs),
        'low': list(qs.filter(score__lte=LOW_SCORE).select_related('patient', 'created_by')
                    .order_by('-created_at')[:20]),
        'comments': list(qs.exclude(comment='').select_related('patient')
                         .order_by('-created_at')[:10]),
    }
    
def summary(days=30):
    now = timezone.now()
    since = now - timedelta(days=days)
    cur = SatisfactionResponse.objects.filter(created_at__gte=since).aggregate(
        n=Count('pk'), avg=Avg('score'))
    prev_avg = (SatisfactionResponse.objects
                .filter(created_at__gte=since - timedelta(days=days), created_at__lt=since)
                .aggregate(a=Avg('score'))['a'])
    avg = cur['avg']
    delta = (avg - prev_avg) if (avg is not None and prev_avg is not None) else None
    return {
        'n': cur['n'], 'avg': avg, 'avg_fa': fmt_avg(avg),
        'delta': delta, 'delta_fa': fmt_avg(abs(delta)) if delta is not None else None,
        'open_complaints': FollowUp.objects.filter(
            reason='complaint', status=FollowUp.STATUS_OPEN).count(),
        'pending_surveys': SurveyInvite.objects.filter(
            used_at__isnull=True, expires_at__gt=now).count(),
    }