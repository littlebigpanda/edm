from django.urls import path
from . import role_pilot_views as v

urlpatterns=[path('mine',v.mine),path('switch',v.switch),path('users',v.users),path('users/<int:target_id>',v.assignments)]
