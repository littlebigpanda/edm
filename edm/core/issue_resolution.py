"""Optional immutable formal release evidence for one issue resolution event."""
import re
from uuid import UUID
from .models import DrawingIssue,Document,Release
from .access import can,visible_iteration
from .services import Forbidden,Conflict,require


def payload(data,action):
    value=data.get('resolution')
    if value is None:return None
    if action!='RESOLVE' or not isinstance(value,dict) or set(value)!={'release_id','snapshot_sha256'}:
        raise ValueError('正式版本依据只能随处理结果提交，须包含发布标识和快照摘要')
    if not isinstance(value['snapshot_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['snapshot_sha256']):
        raise ValueError('正式版本依据摘要无效')
    return {'release_id':str(UUID(str(value['release_id']))),'snapshot_sha256':value['snapshot_sha256']}


def validate(user,issue,value):
    # Same document lock as formal publish/void: no stale basis can slip past a switch.
    doc=Document.objects.select_for_update().get(pk=issue.release.revision.document_id)
    require(user,'view',doc);require(user,'preview',doc)
    release=Release.objects.select_related('revision','snapshot').get(pk=value['release_id'])
    if (release.revision.document_id!=doc.pk or doc.current_release_id!=release.pk or
        release.revision.status!='RELEASED' or release.snapshot.sha256!=value['snapshot_sha256']):
        raise Conflict('关联的正式版已变化或失效，请重新核对；待确认问题可重新打开后提交新的处理依据')
    return release


def option(user,issue_id):
    from .drawing_issues import access,capabilities
    issue=DrawingIssue.objects.select_related('release__revision__document').get(pk=issue_id)
    doc,state=access(user,issue)
    if not capabilities(user,issue,state,doc)['resolve']:raise Forbidden()
    release=doc.current_release
    if not release or release.revision.status!='RELEASED':raise Conflict('当前没有可关联的正式图纸，可填写文字处理依据或待正式发布后重试')
    return {'issue_id':str(issue.pk),'sequence':state['sequence'],
            'release':{'release_id':str(release.pk),'snapshot_sha256':release.snapshot.sha256,
                       'revision':release.revision.label,'document_code':doc.code,'released_at':release.created_at}}


def describe(user,event):
    if not event.resolution_release_id:return None
    release=event.resolution_release;doc=release.revision.document
    return {'release_id':str(release.pk),'snapshot_sha256':event.resolution_sha256,'document_id':str(doc.pk),
            'iteration_id':str(release.snapshot.iteration_id),'revision':release.revision.label,
            'current':doc.current_release_id==release.pk and release.revision.status=='RELEASED',
            'can_open':can(user,'preview',doc) and visible_iteration(user,release.snapshot.iteration)}


def close_basis(user,issue):
    event=issue.events.filter(action='RESOLVE').order_by('-sequence').first()
    if event and event.resolution_release_id:
        validate(user,issue,{'release_id':str(event.resolution_release_id),'snapshot_sha256':event.resolution_sha256})
