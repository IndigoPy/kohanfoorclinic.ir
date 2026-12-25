"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from apps.core.views import custom_403_view 
from apps.core.media import protected_media

urlpatterns = [
    path('', include('apps.users.urls')),
    path('media/<path:path>', protected_media, name='protected-media'),
    path('admin/', admin.site.urls),
    path('users/', include('apps.users.urls')),
    path('core/', include('apps.core.urls')),
    path('reception/', include('apps.reception.urls')),
    path('appointments/', include('apps.appointments.urls', namespace='appointments')),
    path('workshop/', include('apps.workshop.urls')),
    path('calls/', include('apps.calls.urls')),
    path('crm/', include('apps.crm.urls')),
    path('inventory/', include('apps.inventory.urls')),
    path('personnel/', include('apps.personnel.urls')),
]   

handler403 = custom_403_view