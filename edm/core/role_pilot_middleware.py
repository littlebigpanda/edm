"""Fence stale sessions and serialize an authenticated request with actual post changes."""
from django.contrib.auth import logout
from django.contrib.auth.models import User
from django.http import JsonResponse
from . import role_pilot as pilot


def invalid(request,get_response):
    logout(request)
    # The public session bootstrap must still hand the anonymous login form
    # its CSRF token. Delegate to the actual endpoint after dropping identity.
    if request.method=='GET' and request.path=='/api/session':
        return get_response(request)
    return JsonResponse({'error':'活动岗位或授权已变化，请重新登录','code':'role_changed'},status=401,
                        headers={'Cache-Control':'private, no-store','Vary':'Cookie'})


def stream_with_generation(source,pk,version,session_password,principal):
    # Limit checks to blocks of about 256 KiB. A switch waits only for the
    # currently delivered block. Never continue an old open file in a new post.
    def blocks():
        buf=bytearray()
        for chunk in source:
            part=memoryview(chunk)
            while part:
                take=min(262144-len(buf),len(part));buf.extend(part[:take]);part=part[take:]
                if len(buf)==262144:
                    yield bytes(buf)
                    buf.clear()
        if buf:yield bytes(buf)
    stream=blocks()
    while True:
        with pilot.account_lock(pk):
            user=User.objects.select_related('profile').filter(pk=pk,is_active=True).first()
            if not user or user.password!=session_password or user.profile.must_change_password or pilot.signature(user)!=principal or pilot.generation(user)!=version:return
            data=next(stream,None)
            if data is None:return
            yield data


class RolePilotMiddleware:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        if not request.path.startswith('/api/') or not request.user.is_authenticated:return self.get_response(request)
        stamp=request.session.get(pilot.SESSION,0)
        if not pilot.enabled():
            if pilot.BASE_SESSION in request.session:return invalid(request,self.get_response)
            return self.get_response(request)
        old=request.user
        try:primary=old.profile.role
        except User.profile.RelatedObjectDoesNotExist:return self.get_response(request)
        if request.session.get(pilot.BASE_SESSION)!=pilot.signature(old):return invalid(request,self.get_response)
        if primary not in pilot.POSTS and stamp==pilot.generation(old):return self.get_response(request)
        switch=request.path=='/api/role-pilot/switch' and request.method=='POST'
        with pilot.account_lock(old.pk,exclusive=switch):
            user=User.objects.select_related('profile').filter(pk=old.pk,is_active=True).first()
            if not user or user.password!=old.password:return invalid(request,self.get_response)
            current=pilot.state(user)
            if stamp!=current['version']:return invalid(request,self.get_response)
            supplied=request.headers.get('X-EDM-Role-Generation')
            required=bool(stamp) and request.method not in {'GET','HEAD','OPTIONS'} and request.path not in {'/api/login','/api/logout','/api/account/password'}
            if (required or supplied is not None) and supplied!=str(stamp):
                return JsonResponse({'error':'页面岗位已经过时，请刷新后重新核对','code':'role_context_stale'},
                                    status=409,headers={'Cache-Control':'private, no-store','Vary':'Cookie'})
            user._edm_pilot=current
            request.user=user
            result=self.get_response(request)
            if result.streaming:
                result.streaming_content=stream_with_generation(result.streaming_content,user.pk,stamp,user.password,pilot.signature(user))
                if hasattr(result,'file_to_stream'):result.file_to_stream=None
            return result
