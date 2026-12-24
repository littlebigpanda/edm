from .views import api

@api()
def document_export(request):
    from .document_queries import export
    return export(request.user,request.GET)

@api()
def audit_export(request):
    from .audit_queries import export
    return export(request.user,request.GET)

@api()
def document_usage(request,doc_id):
    from .document_usage import data
    return data(request.user,doc_id,request.GET['iteration_id'])
