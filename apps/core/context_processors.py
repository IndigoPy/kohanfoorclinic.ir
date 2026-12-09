def notifications(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return {}

    from apps.reception.models import Notification

    qs = Notification.objects.filter(user_id=user.id)
    return {
        'unread_notifications_count': qs.filter(is_read=False).count(),
        'notifications': list(qs.order_by('is_read', '-created_at')[:15]),
    }