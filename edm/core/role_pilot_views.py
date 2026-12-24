from django.contrib.auth import logout
from django.contrib.auth.models import User
from . import role_pilot as pilot
from .services import require
from .views import api,body
from .administration import user_state


@api()
def mine(request):
    pilot.require_enabled()
    return {**pilot.state(request.user),'labels':pilot.POSTS}


@api(('POST',))
def switch(request):
    version=pilot.switch(request.user,body(request))
    logout(request)
    return {'generation':version,'login_required':True}


@api()
def users(request):
    pilot.require_enabled();require(request.user,'manage')
    return {'items':list(User.objects.filter(is_active=True,is_superuser=False,is_staff=False,profile__role__in=pilot.POSTS)
                         .order_by('username').values('id','username','first_name')),'labels':pilot.POSTS}


@api(('GET','POST'))
def assignments(request,target_id):
    pilot.require_enabled();require(request.user,'manage')
    if request.method=='POST':pilot.assign(request.user,target_id,body(request))
    user=User.objects.select_related('profile').get(pk=target_id,is_active=True,is_superuser=False,is_staff=False,profile__role__in=pilot.POSTS)
    return {**pilot.state(user),'expected_state':user_state(user),'id':user.pk,'username':user.username,'name':user.first_name}
