from .views import api, body


@api()
def content_search(request):
    from .indexed_search import search
    return search(request.user, request.GET)


@api()
def office_preview(request, attachment_id):
    from .indexed_search import office
    return office(request.user,attachment_id,request.GET.get('page','1'))


@api(('POST',))
def copy_preview(request):
    from .document_copy import preview
    return preview(request.user, body(request))


@api(('POST',))
def copy_commit(request):
    from .document_copy import commit
    return commit(request.user, body(request))


@api()
def copy_origin(request, doc_id):
    from .document_copy import provenance
    return provenance(request.user, doc_id)
