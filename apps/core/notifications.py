import logging
from functools import reduce
from operator import or_

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)


def notify_groups(group_names, *, title, message, url='',
                  exclude_user=None, dedupe_today=False):
    """
    برای همه کاربران فعال گروه‌های داده‌شده اعلان می‌سازد (بعد از commit تراکنش جاری).
    dedupe_today=True: اگر امروز همین عنوان و متن برای کاربر ساخته شده، دوباره نساز.
    خطا در ساخت اعلان هرگز جریان اصلی را خراب نمی‌کند.
    """
    group_names = tuple(group_names)
    exclude_id = getattr(exclude_user, 'id', None)
    title = title[:200]
    url = (url or '')[:500]

    def _send():
        try:
            from apps.reception.models import Notification

            cond = reduce(or_, [Q(groups__name__iexact=n) for n in group_names])
            user_ids = set(
                User.objects.filter(is_active=True).filter(cond)
                .values_list('id', flat=True)
            )
            user_ids.discard(exclude_id)

            if dedupe_today and user_ids:
                already = set(Notification.objects.filter(
                    user_id__in=user_ids, title=title, message=message,
                    created_at__date=timezone.localdate(),
                ).values_list('user_id', flat=True))
                user_ids -= already

            Notification.objects.bulk_create([
                Notification(user_id=uid, title=title, message=message, url=url)
                for uid in user_ids
            ])
        except Exception:
            logger.exception('notification creation failed')

    transaction.on_commit(_send)