from django.urls import path

from . import views

app_name = 'inventory'
urlpatterns = [
    path('', views.stock_list, name='list'),
    path('report/', views.report, name='report'),
    path('<int:pk>/', views.material_detail, name='detail'),
    path('<int:pk>/adjust/', views.adjust, name='adjust'),
    path('<int:pk>/waste/', views.waste, name='waste'),
]