from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.utils._os import safe_join

INLINE_TYPES = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.pdf'}


@login_required
def protected_media(request, path):
    full_path = Path(safe_join(settings.MEDIA_ROOT, path))
    if not full_path.is_file():
        raise Http404

    # فایل‌های دیگر (مثل html) فقط دانلود می‌شوند و در مرورگر اجرا نمی‌شوند
    response = FileResponse(
        full_path.open('rb'),
        as_attachment=full_path.suffix.lower() not in INLINE_TYPES,
    )
    response['Cache-Control'] = 'private, no-store'
    return response