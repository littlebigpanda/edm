from django.urls import path
from edm.core.views import api,body
from . import design_reuse,drawing_templates


@api(('POST',))
def assembly(request,manifest_id,operation):
    functions={'preview':design_reuse.preview,'commit':design_reuse.commit}
    return functions[operation](request.user,manifest_id,body(request))


@api(('GET','POST'))
def templates(request):
    if request.method=='POST':return drawing_templates.designate(request.user,body(request))
    return drawing_templates.options(request.user,request.GET.get('q',''))


@api(('POST',))
def template(request,event_id,operation):
    functions={'preview':drawing_templates.preview,'commit':drawing_templates.create}
    return functions[operation](request.user,event_id,body(request))

@api()
def administration_state(request,iteration_id):
    return drawing_templates.administration_state(request.user,iteration_id)


urlpatterns=[
    path('assemblies/<uuid:manifest_id>/<str:operation>',assembly),
    path('templates',templates),
    path('templates/source/<uuid:iteration_id>',administration_state),
    path('templates/<int:event_id>/<str:operation>',template),
]
