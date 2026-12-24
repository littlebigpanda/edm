"""Employee password changes never require permission to administer accounts."""
import hashlib
from datetime import timedelta
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from .models import Profile, LoginAttempt
from .views import api, body, user_data
from .services import audit, Conflict


@api(('POST',), password_change=True)
def change_password(request):
    data = body(request)
    old, new = data.get('old_password'), data.get('new_password')
    if not isinstance(old, str) or not isinstance(new, str) or len(old)>128 or not 12<=len(new)<=128:
        raise ValueError('请输入当前密码；新密码长度为 12—128 位')
    if new != data.get('confirmation'):
        raise ValueError('两次新密码不一致')
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk, is_active=True)
        if user.password != request.user.password:
            raise Conflict('账号密码已变化，请重新登录')
        key=hashlib.sha256(('password-change:'+str(user.pk)).encode()).hexdigest()
        attempt,_=LoginAttempt.objects.get_or_create(key=key)
        if attempt.until and attempt.until>timezone.now():
            return JsonResponse({'error':'当前密码验证失败次数过多，请 5 分钟后重试'},status=429)
        if not user.check_password(old):
            attempt.failures+=1
            if attempt.failures>=5:attempt.until=timezone.now()+timedelta(minutes=5)
            attempt.save()
            audit(user,'password.change.failed',user.pk)
            return JsonResponse({'error':'当前密码不正确'},status=400)
        if user.check_password(new):raise ValueError('新密码不能与当前密码相同')
        try:validate_password(new,user)
        except ValidationError as exc:raise ValueError('；'.join(exc.messages)) from None
        user.set_password(new);user.save(update_fields=['password'])
        Profile.objects.filter(user=user).update(must_change_password=False)
        attempt.failures=0;attempt.until=None;attempt.save()
        audit(user,'password.change',user.pk)
    # Retain this session, rotate its identifier; other sessions fail Django's auth hash check.
    update_session_auth_hash(request,user)
    return {'user':user_data(user),'csrf':get_token(request)}
