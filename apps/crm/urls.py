from django.urls import path

from .views import (dashboard as dashboard_views, followup as followup_views,
                    funnel as funnel_views, messaging as messaging_views,
                    reactivation as reactivation_views, referrers as referrer_views,
                    review as review_views, satisfaction as satisfaction_views,
                    survey as survey_views, tags as tag_views, timeline as views)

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
    path('', dashboard_views.crm_dashboard, name='dashboard'),
    path('funnel/', funnel_views.funnel_view, name='funnel'),
    path('sms-templates/', messaging_views.sms_templates, name='sms-templates'),
    path('referrers/', referrer_views.referrer_list, name='referrers'),
    path('referrers/detail/', referrer_views.referrer_detail, name='referrer-detail'),
    path('patient/<int:patient_id>/tags/', tag_views.patient_tags_update, name='patient-tags'),
    path('reactivation/', reactivation_views.reactivation_list, name='reactivation'),
    path('reactivation/followups/', reactivation_views.reactivation_bulk_followup,
         name='reactivation-bulk'),
    path('satisfaction/', satisfaction_views.satisfaction_report, name='satisfaction'),
    path('s/<str:token>/', survey_views.survey_page, name='survey'),


]
