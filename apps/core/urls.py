from django.urls import path

from . import notification_views as nv
from . import views
from .manager_views import manager_dashboard

urlpatterns = [
    path('dashboard/', views.main_dashboard, name='main-dashboard'),

    # اعلان‌ها
    path('notifications/', nv.notification_center, name='notifications-center'),
    path('notifications/panel/', nv.notification_panel, name='notifications-panel'),
    path('notifications/summary/', nv.notification_summary, name='notifications-summary'),
    path('notifications/read-all/', nv.notifications_read_all, name='notifications-read-all'),
    path('notifications/clear-read/', nv.notifications_clear_read, name='notifications-clear-read'),
    path('notifications/<int:pk>/open/', nv.notification_open, name='notification-open'),
    path('notifications/<int:pk>/toggle/', nv.notification_toggle, name='notification-toggle'),
    path('notifications/<int:pk>/delete/', nv.notification_delete, name='notification-delete'),
    path('notifications/settings/', nv.notification_settings, name='notifications-settings'),
    path('manager/', manager_dashboard, name='manager-dashboard'),
]