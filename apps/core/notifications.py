import logging
from functools import reduce
from operator import or_

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def _clean(category, level):
    from apps.reception.models import Notification
    if category not in Notification.CATEGORY_META:
        category = 'system'
    if level not in Notification.LEVEL_COLORS:
        level = 'info'
    return category, level


def _push(n, toast):
    """اعلان لحظه‌ای از طریق WebSocket؛ خطا نادیده گرفته می‌شود (polling جایگزین است)."""
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(f'ntf_{n.user_id}', {
            'type': 'notify',
            'counts': unread_counts(n.user_id),
            'latest': {'title': n.title, 'message': n.message[:200], 'color': n.level_color},
            'toast': toast,
        })
    except Exception:
        logger.exception('notification push failed')


def _create(user_ids, *, title, message, url, category, level, dedupe_today):
    from apps.reception.models import Notification, NotificationPreference

    if dedupe_today and user_ids:
        already = set(Notification.objects.filter(
            user_id__in=user_ids, title=title, message=message,
            created_at__date=timezone.localdate(),
        ).values_list('user_id', flat=True))
        user_ids = user_ids - already
    if not user_ids:
        return

    prefs = {p.user_id: p for p in
             NotificationPreference.objects.filter(user_id__in=user_ids)}
    now = timezone.now()
    objs = []
    for uid in user_ids:
        p = prefs.get(uid)
        silent = bool(p) and p.is_muted(category, level)
        objs.append(Notification(
            user_id=uid, title=title, message=message, url=url,
            category=category, level=level,
            is_read=silent, read_at=now if silent else None))

    for n in Notification.objects.bulk_create(objs):
        if not n.is_read:
            p = prefs.get(n.user_id)
            _push(n, toast=p.show_toast if p else True)


def notify_groups(group_names, *, title, message, url='', category='system', level='info',
                  exclude_user=None, dedupe_today=False):
    """اعلان برای همه‌ی کاربران فعال گروه‌ها (بعد از commit). خطا جریان اصلی را خراب نمی‌کند."""
    group_names = tuple(group_names)
    if not group_names:
        return
    exclude_id = getattr(exclude_user, 'id', None)
    title, url = title[:200], (url or '')[:500]
    category, level = _clean(category, level)

    def _send():
        try:
            cond = reduce(or_, [Q(groups__name__iexact=n) for n in group_names])
            ids = set(User.objects.filter(is_active=True).filter(cond)
                      .values_list('id', flat=True))
            ids.discard(exclude_id)
            _create(ids, title=title, message=message, url=url,
                    category=category, level=level, dedupe_today=dedupe_today)
        except Exception:
            logger.exception('notification creation failed')

    transaction.on_commit(_send)


def notify_users(users, *, title, message, url='', category='system', level='info',
                 exclude_user=None, dedupe_today=False):
    """اعلان برای کاربران مشخص (آبجکت یا id)."""
    ids = {getattr(u, 'id', u) for u in users if u}
    ids.discard(getattr(exclude_user, 'id', None))
    if not ids:
        return
    title, url = title[:200], (url or '')[:500]
    category, level = _clean(category, level)

    def _send():
        try:
            _create(ids, title=title, message=message, url=url,
                    category=category, level=level, dedupe_today=dedupe_today)
        except Exception:
            logger.exception('notification creation failed')

    transaction.on_commit(_send)


def unread_counts(user_id):
    """{'all': N, 'measurement': n, ...} با یک کوئری."""
    from apps.reception.models import Notification

    counts = {k: 0 for k in Notification.CATEGORY_META}
    rows = (Notification.objects.filter(user_id=user_id, is_read=False)
            .order_by().values('category').annotate(n=Count('id')))
    for r in rows:
        counts[r['category']] = counts.get(r['category'], 0) + r['n']
    counts['all'] = sum(counts.values())
    return counts


def category_tabs(counts):
    from apps.reception.models import Notification

    tabs = [{'key': 'all', 'label': 'همه', 'icon': 'fa-layer-group', 'count': counts['all']}]
    for key, (label, icon) in Notification.CATEGORY_META.items():
        tabs.append({'key': key, 'label': label, 'icon': icon, 'count': counts.get(key, 0)})
    return tabs