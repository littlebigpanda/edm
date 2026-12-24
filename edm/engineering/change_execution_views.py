from edm.core.views import api,body
from . import change_execution as tasks
from .models import ChangeExecutionTask

@api()
def index(request):return tasks.listing(request.user,request.GET)

@api()
def export(request):
    from .change_execution_exports import export as generate
    return generate(request.user,request.GET)

@api(('GET','POST'))
def context(request,change_id):
    if request.method=='POST':return tasks.create(request.user,change_id,body(request))
    if request.GET:raise ValueError('工程落实页不接受附加查询条件')
    return tasks.context(request.user,change_id)

@api(('GET','POST'))
def detail(request,task_id):
    if request.method=='POST':return tasks.act(request.user,task_id,body(request))
    return tasks.describe(request.user,ChangeExecutionTask.objects.select_related('snapshot__change','created_by').get(pk=task_id),True)
