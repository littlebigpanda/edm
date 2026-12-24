from . import object_permissions
from .views import api


@api()
def detail(request, kind, object_id):
    if request.GET:
        raise ValueError('本人权限说明不接受查询参数')
    return object_permissions.explain(request.user, kind, object_id)
