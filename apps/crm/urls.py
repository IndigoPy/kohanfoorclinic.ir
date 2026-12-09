from django.urls import path

from . import followup_views, review_views, views

app_name = 'crm'

urlpatterns = [
    path('patient/<int:patient_id>/timeline/', views.patient_timeline, name='timeline'),
    path('patient/<int:patient_id>/events/add/', views.add_event, name='add-event'),
    path('events/<int:event_id>/delete/', views.delete_event, name='delete-event'),

    # پیگیری‌ها
    path('followups/', followup_views.followup_list, name='followup-list'),
    path('followups/create/', followup_views.followup_create, name='followup-create'),
    path('followups/<int:pk>/<str:action>/', followup_views.followup_action, name='followup-action'),
    path('patient/<int:patient_id>/followups/', followup_views.patient_followups, name='patient-followups'),

    # شماره‌های مشترک (تماس/پیامک گوشی که پرونده‌اش مشخص نیست)
    path('review/', review_views.review_queue, name='review-queue'),
    path('review/<int:event_id>/resolve/', review_views.review_resolve, name='review-resolve'),
]
