from django.urls import path

from . import views

app_name = 'personnel'
urlpatterns = [
    path('', views.report_list, name='list'),
    path('report/', views.report_edit, name='edit'),
    path('report/<int:pk>/', views.report_detail, name='detail'),
    path('monthly/', views.monthly, name='monthly'),
    path('monthly/<int:user_id>/<int:year>/<int:month>/approve/', views.approve_month, name='approve-month'),
]
