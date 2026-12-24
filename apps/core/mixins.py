from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin

from .decorators import group_required, user_in_groups

STAFF_GROUPS = ('Reception', 'Examiner')


class StaffRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """برای ویوهای کلاسی"""
    def test_func(self):
        return user_in_groups(self.request.user, *STAFF_GROUPS)


def staff_view(view):
    """برای ویوهای تابعی"""
    return login_required(group_required(*STAFF_GROUPS)(view))