from django.urls import path

from . import views, planning, attendance, payroll

app_name = 'personnel'
urlpatterns = [
    path('record/', payroll.record, name='record'),
    path('attendance/', attendance.attendance, name='attendance'),
    path('tasks/', planning.tasks, name='tasks'),
    path('calendar/', planning.calendar, name='calendar'),
    path('requests/', views.staff_requests, name='requests'),
    path('', views.report_list, name='list'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('export/<int:year>/<int:month>/', views.export_month, name='export'),
    path('report/', views.report_edit, name='edit'),
    path('report/<int:pk>/', views.report_detail, name='detail'),
    path('monthly/', views.monthly, name='monthly'),
    path('monthly/<int:user_id>/<int:year>/<int:month>/approve/', views.approve_month, name='approve-month'),
]
