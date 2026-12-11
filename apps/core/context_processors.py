def notifications(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return {}

    from apps.core.notifications import category_tabs, unread_counts
    from apps.reception.models import Notification

    counts = unread_counts(user.id)
    return {
        'unread_notifications_count': counts['all'],
        'notification_tabs': category_tabs(counts),
        # lazy است؛ فقط اگر قالب (مثل base_dashboard) بخواند اجرا می‌شود
        'notifications': (Notification.objects.filter(user_id=user.id)
                          .order_by('is_read', '-created_at')[:10]),
    }