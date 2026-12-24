from django.urls import path
from . import approval_policy as policy
from .views import api,body
from .services import Conflict


@api()
def inbox(request):
    before=request.GET.get('before')
    initial=policy.inbox(request.user,before)
    if initial!=policy.inbox(request.user,before):raise Conflict('待办或权限已变更，请刷新')
    return initial


@api(('GET','POST'))
def detail(request,ident):
    if request.method=='POST':return policy.act(request.user,ident,body(request))
    initial=policy.read(request.user,ident)
    if initial!=policy.read(request.user,ident):raise Conflict('会签或代办设置已变更，请刷新')
    return initial

urlpatterns=[path('inbox',inbox),path('<int:ident>',detail)]
