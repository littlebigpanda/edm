from .views import api,body
from .query_tools import number
from . import library_presets as presets


def payload(request):
    data=body(request)
    if not isinstance(data,dict):raise ValueError('请求须为对象')
    return data


@api(('GET','POST'))
def collections(request):
    return presets.collections(request.user) if request.method=='GET' else presets.collection_write(request.user,payload(request))


@api(('GET','POST'))
def collection(request,entry_id):
    return presets.collection_detail(request.user,entry_id) if request.method=='GET' else presets.collection_write(request.user,payload(request),entry_id)


@api(('GET','POST'))
def searches(request):
    if request.method=='POST':return presets.team_write(request.user,payload(request))
    return presets.team_list(request.user,number(request.GET.get('page','1'),'页码'),
                             number(request.GET['group'],'用户组') if request.GET.get('group') else None)


@api(('POST',))
def search(request,entry_id):
    return presets.team_write(request.user,payload(request),entry_id)
