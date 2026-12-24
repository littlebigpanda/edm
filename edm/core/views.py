import functools
import hashlib
import io
import json
import logging
import mimetypes
import re
import zipfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User, Group
from django.db import IntegrityError, connection, transaction
from django.db.models import Q,OuterRef,Subquery,Exists,Prefetch
from django.http import JsonResponse, HttpResponse, StreamingHttpResponse, FileResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from .models import *
from .services import *
from .access import actions_for, document_actions, can, role, visible_iteration, visible_documents, ROLES
from .storage import path_for, verify
from .attributes import TEMPLATES,GENERAL,iteration_metadata

log=logging.getLogger(__name__)

def api(methods=('GET',), auth=True, password_change=False):
    def decorate(func):
        @functools.wraps(func)
        def wrapped(request,*args,**kwargs):
            if request.method not in methods: return JsonResponse({'error':'不支持此请求方法'},status=405)
            if auth and (not request.user.is_authenticated or not request.user.is_active): return JsonResponse({'error':'请重新登录'},status=401)
            if auth and not password_change and Profile.objects.filter(user=request.user,must_change_password=True).exists():
                return JsonResponse({'error':'请先修改初始或重置密码','code':'password_change_required'},status=403,headers={'Cache-Control':'no-store, private'})
            try:
                response=func(request,*args,**kwargs)
                if isinstance(response,dict) or isinstance(response,list): response=JsonResponse(response,safe=isinstance(response,dict))
            except Forbidden:
                audit(request.user,'access.denied',kwargs.get('doc_id',kwargs.get('attachment_id','')),path=request.path)
                response=JsonResponse({'error':'资料不存在或无访问权限'},status=404)
            except ObjectDoesNotExist:
                response=JsonResponse({'error':'资料不存在或无访问权限'},status=404)
            except (Conflict,IntegrityError) as exc:
                response=JsonResponse({'error':str(exc) if isinstance(exc,Conflict) else '并发冲突或编号已存在，未覆盖任何资料'},status=409)
            except (ValueError,TypeError,KeyError) as exc: response=JsonResponse({'error':str(exc)},status=400)
            except Exception:
                log.exception('API failed')
                response=JsonResponse({'error':'操作失败，未完成提交；请保留本地文件并联系管理员'},status=500)
            response['Cache-Control']='no-store, private'
            response['Vary']='Cookie'
            return response
        return wrapped
    return decorate

def body(request):
    return json.loads(request.body or b'{}')

def user_data(u):
    from .role_pilot import effective_key,generation
    return {'id':u.pk,'username':u.username,'name':u.first_name or u.username,'role':role(u),
            'role_key':effective_key(u),'role_generation':generation(u),'actions':sorted(actions_for(u)),
            'company_id':u.profile.company_id,'department_id':u.profile.department_id,
            'must_change_password':u.profile.must_change_password}

def csrf_failure(request,reason=''):
    """Explain rejected logins without reflecting headers or issuing a new token on a rejected POST."""
    if request.path_info!='/api/login':
        from django.views.csrf import csrf_failure as default_failure
        return default_failure(request,reason=reason)
    if reason.startswith(('Origin checking failed','Referer checking failed')):
        code='login_origin'
        message='登录地址校验失败。请使用管理员提供的完整入口，核对协议和端口。若仍失败，请联系管理员检查反向代理和受信任来源。'
    elif reason.startswith('CSRF cookie not set'):
        code='login_cookie'
        message='未收到登录所需的 Cookie。请允许本站使用 Cookie，再重新登录。'
    else:
        code='login_token'
        message='登录校验已过期。请重新点击登录，系统将获取新的校验信息。'
    return JsonResponse({'code':code,'error':message},status=403,headers={'Cache-Control':'private, no-store'})


@api(auth=False)
def session(request):
    origin=None
    if settings.SESSION_COOKIE_SECURE:
        # Only an explicit site hostname can be a login destination, never a wildcard or request parameter.
        origins=[v for v in settings.CSRF_TRUSTED_ORIGINS if v.startswith('https://')
                 and v[8:] in settings.ALLOWED_HOSTS and '*' not in v and ':' not in v[8:]]
        if len(origins)==1:
            origin=origins[0]
    return {'csrf':get_token(request),'demo_mode':settings.DEMO_MODE,'trial_mode':settings.EDM_TRIAL_MODE,
            'login_origin':origin,'user':user_data(request.user) if request.user.is_authenticated and request.user.is_active else None}

@api(('POST',),auth=False)
def signin(request):
    data=body(request)
    if not isinstance(data,dict) or type(data.get('remember',False)) is not bool:
        raise ValueError('记住登录状态必须为布尔值')
    remember=data.get('remember',False)
    username=str(data.get('username',''))[:150]
    key=hashlib.sha256((request.META.get('REMOTE_ADDR','')+'|'+username).encode()).hexdigest()
    with transaction.atomic():
        # Keep the row locked through authentication and the final outcome. The
        # unique key also serializes first-use creation; get_or_create retries
        # its SELECT FOR UPDATE after a concurrent insert wins.
        attempt,_=LoginAttempt.objects.select_for_update().get_or_create(key=key)
        now=timezone.now()
        if attempt.until and attempt.until>now:
            return JsonResponse({'error':'登录失败次数过多，请 5 分钟后重试'},status=429)
        # A completed cooldown starts a new five-attempt window. Unblocked
        # failures otherwise remain consecutive until a successful login.
        if attempt.until:
            attempt.failures=0;attempt.until=None
        user=authenticate(request,username=username,password=data.get('password',''))
        if not user or not user.is_active or not hasattr(user,'profile'):
            attempt.failures+=1
            if attempt.failures>=5: attempt.until=timezone.now()+timedelta(minutes=5)
            attempt.save(update_fields=['failures','until']);audit(None,'login.failed',username)
            # Return normally so the failure counter and audit are committed.
            return JsonResponse({'error':'账号或密码不正确'},status=401)
        attempt.failures=0;attempt.until=None;attempt.save(update_fields=['failures','until'])
        # Same-account reauthentication must not extend an old session identifier.
        if request.user.is_authenticated:
            request.session.flush()
        login(request,user)
        # A datetime keeps the deadline fixed across password changes and other session writes.
        request.session.set_expiry(timezone.now()+timedelta(days=30) if remember else None)
        audit(user,'login.success',remember=remember)
        return {'user':user_data(user),'csrf':get_token(request)}

@api(('POST',),password_change=True)
def signout(request):
    audit(request.user,'logout');logout(request);return {'ok':True}

@api()
def bootstrap(request):
    from .approval_policy import inbox as enterprise_inbox
    from .file_formats import ORIGINAL_FORMATS
    u=request.user
    from .access import scope_permissions
    allowed=scope_permissions(u,{'view','create'})
    scopes=[{'id':s.pk,'name':s.name,'private':s.private,'company_id':s.company_id,
             'parent_id':s.parent_id if s.parent_id in allowed else None,
             'create':'create' in allowed[s.pk]} for s in Scope.objects.filter(pk__in=allowed).order_by('name','pk')]
    return {'user':user_data(u),'scopes':scopes,'companies':list(Company.objects.values('id','name')),
            'archival_formats':sorted(ORIGINAL_FORMATS),
            'enterprise_approvals_enabled':settings.ENTERPRISE_APPROVALS_ENABLED,
            'enterprise_approvals_pending':bool(enterprise_inbox(u)['items']) if not settings.ENTERPRISE_APPROVALS_ENABLED else False,
            'role_pilot':settings.EDM_ROLE_PILOT_ENABLED,'max_file_bytes':settings.MAX_FILE_BYTES,'max_packet_bytes':settings.MAX_PACKET_BYTES,
            'manage':can(u,'manage'),'audit':can(u,'audit'),'actions':sorted(actions_for(u)),
            'attribute_templates':__import__('edm.core.configuration',fromlist=['attribute_templates']).attribute_templates()}

@api()
def workbench(request):
    from .workbench import data
    return data(request.user,request.GET.get('kind',''),request.GET.get('page',1),request.GET.get('q',''))

@api()
def operations(request):
    require(request.user,'manage')
    from .operations import data
    result=data()
    # Diagnostics include backup locations. Recheck current account privileges
    # after collecting them rather than returning a revoked administrator's data.
    current=User.objects.select_related('profile').get(pk=request.user.pk)
    require(current,'manage')
    if current.profile.must_change_password:
        return JsonResponse({'error':'请先修改初始或重置密码','code':'password_change_required'},status=403)
    return result


@api(('POST',))
def retry_text_index(request):
    from .index_health import retry
    require(request.user,'manage')
    return retry(request.user,body(request))

def doc_summary(user,doc,*,production=None):
    if production is None:production=role(user)=='production'
    if hasattr(doc,'active_label'):
        label=doc.active_label;status=doc.active_status;iteration_number=doc.active_iteration
    else:
        rev=doc.current_release.revision if production and doc.current_release_id else active_revision(doc)
        label=rev.label;status=rev.status;iteration_number=rev.head.number if rev.head_id else None
    if hasattr(doc,'display_title'):
        title=doc.display_title;category=doc.display_category
    else:
        if hasattr(doc,'active_label'):
            rev=doc.current_release.revision if production and doc.current_release_id else active_revision(doc)
        metadata=rev.head.metadata if rev.head_id else {}
        if production:
            fixed=doc.current_release.snapshot.manifest.get('document',{}) if doc.current_release_id else {}
            title=metadata.get('title') or fixed.get('title') or doc.code
            category=metadata.get('category') or fixed.get('category') or ''
        else:
            title=metadata.get('title',doc.title);category=metadata.get('category',doc.category)
    return {'id':str(doc.pk),'code':doc.code,'namespace':doc.namespace,'title':title,'legacy_code':doc.legacy_code,
            'category':category,'owner':doc.owner.name,'scope':doc.scope.name,'scope_id':doc.scope_id,
            'version':None if production else doc.version,'revision':label,'status':status,'iteration':iteration_number,
            'current_release':str(doc.current_release_id) if doc.current_release_id else None,
            'current_revision':doc.current_release.revision.label if doc.current_release_id else None,
            'verification':doc.verification,'origin':{} if production else doc.origin}

@api(('GET','POST'))
def documents(request):
    if request.method=='POST':
        data=body(request);doc=create_document(request.user,Scope.objects.get(pk=data['scope_id']),data)
        return {'id':str(doc.pk)}
    from .document_queries import results
    return results(request.user,request.GET)


def attachment_data(a):
    result={'id':str(a.pk),'name':a.name,'path':a.path,'role':a.role,'sha256':a.blob.sha256,'size':a.blob.size,'pairing_note':a.pairing_note}
    if hasattr(a,'preview'):
        from .drawing_jobs import preview_data
        result['preview']=preview_data(a.preview)
    return result

@api()
def detail(request,doc_id):
    doc=Document.objects.select_related('scope__parent','owner','lock_owner','current_release__snapshot').get(pk=doc_id)
    require(request.user,'view',doc)
    production=role(request.user)=='production'
    if production and (not doc.current_release_id or doc.current_release.revision.status!='RELEASED'
            or doc.current_release.revision.head_id!=doc.current_release.snapshot.iteration_id): raise Forbidden()
    result=doc_summary(request.user,doc)
    result['favorite']=Favorite.objects.filter(user=request.user,document=doc).exists()
    result['watching']=DocumentWatch.objects.filter(user=request.user,document=doc).exists()
    result['actions']=sorted(document_actions(request.user,doc))
    result['lock']={'owner':doc.lock_owner.first_name or doc.lock_owner.username,'mine':doc.lock_owner_id==request.user.pk,
        'until':doc.lock_until.isoformat() if doc.lock_until else None,
        'expired':not doc.lock_until or doc.lock_until<=timezone.now(),
        'token':str(doc.lock_token) if doc.lock_owner_id==request.user.pk else None} if doc.lock_owner_id and not production else None
    from .detail_history import serialize
    result['revisions'],window=serialize(doc,result['actions'],role(request.user)=='production',request.GET,attachment_data)
    result['history_window']=window
    if result['status']=='DRAFT' and {'edit','preview'}<=set(result['actions']) and window['mode']!='history':
        from .workbench import current_return
        head=next((item['id'] for r in result['revisions'] for item in r['iterations'] if item['is_work_head']),None)
        result['returned']=current_return(request.user,head)
    result['withdrawable_draft']=('edit' in result['actions'] and doc.created_by_id==request.user.pk and doc.verification=='NEW'
        and not doc.current_release_id and not doc.lock_owner_id and result['status']=='DRAFT')
    approvals=[]
    from .approval_deadlines import summary as deadline_summary
    from .flow_assignments import actor_ids
    approval_qs=Approval.objects.filter(snapshot__iteration__revision__document=doc).select_related(
        'snapshot__iteration__revision__document','snapshot__release__actor').prefetch_related(
        Prefetch('decisions',queryset=Decision.objects.select_related('actor').order_by('created_at','pk'))).order_by('-pk')
    if window['mode'] in {'focus','history'}:approval_qs=approval_qs.none()
    for a in approval_qs:
        if not visible_iteration(request.user,a.snapshot.iteration): continue
        reviewer_id,approver_id=actor_ids('document',a)
        iteration=a.snapshot.iteration
        published=getattr(a.snapshot,'release',None)
        change_id=a.snapshot.manifest.get('engineering',{}).get('change_id')
        initiator=a.snapshot.manifest.get('workflow',{}).get('submitted_by')
        is_work=not published and iteration.revision.head_id==iteration.pk and iteration.revision.label==result['revision']
        display_status=iteration.revision.status if published else a.status
        approvals.append({'id':a.pk,'snapshot_id':str(a.snapshot_id),'hash':a.snapshot.sha256,'iteration_id':str(a.snapshot.iteration_id),
            'revision':iteration.revision.label,'iteration':iteration.number,'display_status':display_status,
            'submitted_at':a.snapshot.created_at.isoformat(),
            'published':{'id':str(published.pk),'at':published.created_at.isoformat(),
                         'actor':published.actor.first_name or published.actor.username,
                         'current':published.pk==doc.current_release_id and display_status=='RELEASED'} if published else None,
            'enterprise_policy_active':a.sign_requirements.exists() or a.delegations.exists(),
            'change_id':change_id,'deadlines':deadline_summary(request.user,a),
            'status':a.status,'reviewer':reviewer_id,'approver':approver_id,'original_reviewer':a.reviewer_id,'original_approver':a.approver_id,'template':a.template_version,
            'can_publish':not change_id and is_work and a.status=='APPROVED' and iteration.revision.status=='APPROVED' and can(request.user,'publish',doc) and independent_publisher(request.user,a),
            'can_withdraw':not change_id and is_work and a.status in {'REVIEW','APPROVAL','APPROVED'} and
                           initiator==request.user.pk and 'submit' in result['actions'],
            'decisions':[{'stage':d.stage,'actor_id':d.actor_id,'actor':d.actor.first_name or d.actor.username,
                          'result':d.result,'comment':d.comment,'created_at':d.created_at} for d in a.decisions.all()]})
    result['approvals']=approvals
    result['reviewers']=[];result['approvers']=[]
    candidates=User.objects.filter(is_active=True).select_related('profile').order_by('pk')
    if window['mode'] in {'focus','history'} or production:candidates=candidates.none()
    for candidate in candidates:
        if not {'review','approve'}.intersection(actions_for(candidate)):continue
        permitted=document_actions(candidate,doc)
        if not {'view','preview'}<=permitted:continue
        row={'id':candidate.pk,'name':candidate.first_name or candidate.username}
        if 'review' in permitted:result['reviewers'].append(row)
        if 'approve' in permitted:result['approvers'].append(row)
    from .configuration import workflow_definition
    result['workflow_template']=workflow_definition(result['category'])
    releases=Release.objects.filter(revision__document=doc).select_related('revision','snapshot__iteration__revision__document').order_by('-created_at')
    if window['mode']=='focus':releases=releases.filter(pk=doc.current_release_id)
    if window['mode']=='history':
        releases=releases.filter(snapshot__iteration_id__in=[it['id'] for rev in result['revisions'] for it in rev['iterations']])
    result['releases']=[{'id':str(r.pk),'revision':r.revision.label,'snapshot_id':str(r.snapshot_id),'hash':r.snapshot.sha256,'created_at':r.created_at.isoformat()}
        for r in releases if visible_iteration(request.user,r.snapshot.iteration)]
    from .void_flows import assignee,assignment_version
    result['void_requests']=[{'id':v.pk,'release_id':str(v.release_id),'status':v.status,'reason':v.reason,'approver_id':assignee(v).pk,
        'snapshot_hash':v.release.snapshot.sha256,'assignment_version':assignment_version(v),'kind':'document_void'}
        for v in VoidRequest.objects.filter(release__revision__document=doc).select_related('release__snapshot__iteration__revision')
        if role(request.user)!='production' and can(request.user,'preview',doc) and visible_iteration(request.user,v.release.snapshot.iteration)]
    from .recent_documents import record
    record(request.user, doc)
    from .document_bundles import actor
    fresh=actor(request.user)
    current=Document.objects.select_related('scope__parent').get(pk=doc.pk)
    require(fresh,'view',current)
    if current.version!=doc.version or role(fresh)!=role(request.user) or set(result['actions'])!=document_actions(fresh,current):
        raise Conflict('图纸版本或权限已变化，请刷新')
    return result

@api()
def comparison_options(request,doc_id):
    from .detail_history import visible
    from .document_bundles import actor
    page=int(request.GET.get('page','1'))
    kind=request.GET.get('kind','pdf')
    if kind not in {'pdf','iterations'}:raise ValueError('对照选项类型无效')
    if not 1<=page<=100000:raise ValueError('页码无效')
    def result(user):
        d=Document.objects.select_related('scope__parent','current_release__snapshot','current_release__revision').get(pk=doc_id)
        actions=document_actions(user,d)
        if not {'view','preview'}<=actions: raise Forbidden()
        it,_=visible(d,actions,role(user)=='production',active_revision(d))
        if kind=='iterations':
            rows=list(it.select_related('revision')[(page-1)*50:page*50+1])
            return {'page':page,'more':len(rows)>50,'items':[
                {'id':str(i.pk),'label':f'{i.revision.label}.{i.number}','created_at':i.created_at.isoformat()} for i in rows[:50]]}
        qs=Attachment.objects.filter(iteration__in=it,name__iendswith='.pdf').select_related('iteration__revision').order_by('-iteration__revision__number','-iteration__number','path','pk')
        rows=list(qs[(page-1)*50:page*50+1])
        return {'page':page,'more':len(rows)>50,'items':[{'id':str(a.pk),'label':f'{a.iteration.revision.label}.{a.iteration.number} · {a.path}'} for a in rows[:50]]}
    first=result(request.user)
    if first!=result(actor(request.user)):raise Conflict('版本或权限已变化，请重新核对')
    return first


@api()
def iteration_comparison(request,doc_id):
    from .history import compare_iterations
    if any(len(request.GET.getlist(key))!=1 for key in ('before','after')):
        raise ValueError('请选择两个确定的迭代')
    return compare_iterations(request.user,doc_id,request.GET['before'],request.GET['after'])

@api(('POST',))
def command(request,doc_id,action):
    data=body(request)
    if action=='metadata':
        from .document_maintenance import amend
        return amend(request.user,doc_id,data)
    if action=='checkout': d=checkout(request.user,doc_id,data.get('version')); return {'version':d.version,'token':str(d.lock_token)}
    if action=='unlock-preview':
        require(request.user,'unlock')
        d=Document.objects.only('version','lock_owner_id','lock_until').get(pk=doc_id)
        if not d.lock_owner_id: raise Conflict('该图纸当前未检出')
        return {'version':d.version,'owner_id':d.lock_owner_id,'until':d.lock_until}
    if action=='unlock': d=unlock(request.user,doc_id,str(data.get('reason','')),data.get('force') is True,version=data.get('version'),token=data.get('token'));return {'version':d.version}
    if action=='new-revision': r=new_revision(request.user,doc_id,data.get('version'),str(data.get('reason','')));return {'revision':r.label}
    if action=='restore':
        from .history import restore
        return restore(request.user,doc_id,data['source_iteration_id'],data.get('version'),str(data.get('reason','')),data.get('token'))
    if action=='submit':
        a=submit(request.user,doc_id,data.get('version'),int(data['reviewer_id']),int(data['approver_id']),
                 review_due_on=data.get('review_due_on'),approval_due_on=data.get('approval_due_on'))
        return {'approval_id':a.pk}
    if action=='verify-origin': verify_origin(request.user,doc_id,str(data.get('reason','')));return {'ok':True}
    if action=='request-void': obj=request_void(request.user,doc_id,int(data['approver_id']),data.get('reason',''),int(data['version']),str(data['release_id']));return {'id':obj.pk}
    raise ValueError('未知文档操作')

@api(('POST',))
def upload(request,doc_id):
    doc=Document.objects.get(pk=doc_id);require(request.user,'view',doc);require(request.user,'edit',doc)
    # Check authorization and lock before accepting candidate content; recheck under row lock at commit.
    expected(doc,request.POST.get('version'))
    if (doc.lock_owner_id!=request.user.pk or str(doc.lock_token)!=request.POST.get('token')
            or not doc.lock_until or doc.lock_until<=timezone.now()):raise Conflict('请先检出当前版本')
    meta=json.loads(request.POST.get('manifest','[]'))
    uploads=request.FILES.getlist('files')
    if not isinstance(meta,list) or len(meta)!=len(uploads) or not all(isinstance(row,dict) for row in meta):
        raise ValueError('请核对文件与清单的对应关系')
    reason=request.POST.get('reason','')
    if not reason.strip() or len(reason)>500:raise ValueError('检入原因须为 1—500 个字符')
    if any(not isinstance(row.get('pairing_note',''),str) or len(row.get('pairing_note',''))>300 for row in meta):
        raise ValueError('配套核验说明不能超过 300 个字符')
    attributes=json.loads(request.POST.get('attributes','{}'));iteration_metadata(doc,attributes)
    if 'attachment_plan' in request.POST:
        from .attachment_update import validate_selection,check_packet,commit
        if len(request.POST.getlist('attachment_plan'))!=1:raise ValueError('只能提供一份附件计划')
        selection=json.loads(request.POST['attachment_plan'])
        _,retained=validate_selection(request.user,doc,selection)
        check_packet(retained,[(f.size,str(row.get('path') or f.name)) for f,row in zip(uploads,meta)])
        prepared=prepare_files(uploads,meta)
        doc=commit(request.user,doc_id,request.POST.get('version'),request.POST.get('token'),prepared,reason,attributes,selection)
    else:
        prepared=prepare_files(uploads,meta)
        doc=checkin(request.user,doc_id,request.POST.get('version'),request.POST.get('token'),prepared,reason,metadata={'attributes':attributes})
    return {'version':doc.version}

@api(('POST',))
def approval_command(request,approval_id,action):
    data=body(request)
    if action=='decide': a=decide(request.user,approval_id,str(data['result']),str(data.get('comment','')));return {'status':a.status}
    if action=='withdraw': withdraw(request.user,approval_id,str(data.get('reason','')));return {'ok':True}
    if action=='publish': r=publish(request.user,approval_id);return {'release_id':str(r.pk)}
    raise ValueError('未知审批操作')

@api()
def snapshot_view(request,approval_id):
    approval=Approval.objects.get(pk=approval_id)
    if not visible_iteration(request.user,approval.snapshot.iteration): raise Forbidden()
    audit(request.user,'snapshot.read',approval.snapshot_id)
    return {'id':str(approval.snapshot_id),'sha256':approval.snapshot.sha256,'manifest':approval.snapshot.manifest}

@api()
def snapshot_comparison(request,approval_id):
    from .history import comparison
    return comparison(request.user,approval_id)

def chunks(path,start,length):
    with open(path,'rb') as f:
        f.seek(start)
        while length>0:
            data=f.read(min(length,256*1024))
            if not data: return
            length-=len(data);yield data

@api(('GET','HEAD'))
def file_view(request,attachment_id,kind):
    a=Attachment.objects.select_related('iteration__revision__document__scope__parent','blob').get(pk=attachment_id)
    doc=a.iteration.revision.document
    # A manufacturing context never overrides production's current-release rule.
    if role(request.user)=='production' and not visible_iteration(request.user,a.iteration):raise Forbidden()
    if request.GET.get('baseline'):
        from edm.manufacturing.context import authorize_file
        authorize_file(request.user,a,request.GET['baseline'],request.GET.get('rework'))
    elif request.GET.get('rework') or not visible_iteration(request.user,a.iteration): raise Forbidden()
    suffix=Path(a.name).suffix.lower()
    if kind=='preview':
        require(request.user,'preview',doc)
        if suffix=='.pdf': blob=a.blob;mime='application/pdf'
        elif suffix in {'.png','.jpg','.jpeg','.webp'}:
            from .file_formats import validate_image
            blob=a.blob;mime=validate_image(blob,suffix)
        elif suffix in {'.step','.stp'} and hasattr(a,'preview') and a.preview.status=='SUCCESS': blob=a.preview.output;mime='model/gltf-binary'
        else: raise ValueError('此文件暂无可用预览，请下载原件或查看任务状态')
    elif kind=='download':
        if not can(request.user,'download',doc):
            if suffix!='.pdf' or not can(request.user,'download_pdf',doc): raise Forbidden()
        blob=a.blob;mime=mimetypes.guess_type(a.name)[0] or 'application/octet-stream'
    else: raise ValueError('未知文件读取方式')
    p=path_for(blob)
    if not p.is_file() or p.stat().st_size!=blob.size: raise ValueError('文件缺失，请联系管理员恢复')
    start=0;end=blob.size-1;status=200
    if request.headers.get('Range'):
        match=re.fullmatch(r'bytes=(\d*)-(\d*)',request.headers['Range'])
        if not match or (not match[1] and not match[2]): return HttpResponse(status=416,headers={'Content-Range':f'bytes */{blob.size}'})
        if match[1]: start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
        else: start=max(0,blob.size-int(match[2]))
        if start>end or start>=blob.size: return HttpResponse(status=416,headers={'Content-Range':f'bytes */{blob.size}'})
        status=206
    length=end-start+1
    response=HttpResponse(content_type=mime,status=status) if request.method=='HEAD' else StreamingHttpResponse(chunks(p,start,length),content_type=mime,status=status)
    response['Accept-Ranges']='bytes';response['Content-Length']=str(length)
    if status==206: response['Content-Range']=f'bytes {start}-{end}/{blob.size}'
    response['Content-Disposition']=f'{"attachment" if kind=="download" else "inline"}; filename*=UTF-8\'\'{quote(a.name)}'
    response['X-Content-SHA256']=blob.sha256
    audit(request.user,'file.'+kind,doc.pk,attachment=str(a.pk),blob=str(blob.pk),sha256=blob.sha256,range=request.headers.get('Range',''))
    return response


@api()
def current_drawing(request,doc_id):
    """Small current-release check for open production views; no draft metadata."""
    from .drawing_status import requested_context,authorize_context
    context=requested_context(request.GET)
    doc=Document.objects.select_related('current_release__revision','current_release__snapshot').get(pk=doc_id)
    require(request.user,'view',doc)
    release=doc.current_release
    if role(request.user)=='production' and not release:raise Forbidden()
    available=bool(release and release.revision.status=='RELEASED')
    preview_allowed=can(request.user,'preview',doc)
    if available and preview_allowed:authorize_context(request.user,doc,release,context)
    return {'document_id':str(doc.pk),'available':available,'preview_allowed':preview_allowed,
        'context':context if available and preview_allowed else None,
        'iteration_id':str(release.snapshot.iteration_id) if available else None,
        'release_id':str(release.pk) if available else None,'revision':release.revision.label if available else None}

@api(('POST',))
def retry_preview(request,job_id):
    from .drawing_jobs import reset_preview
    from .document_bundles import actor
    with transaction.atomic():
        user=actor(request.user)
        doc=Document.objects.select_for_update().get(pk=PreviewJob.objects.values_list(
            'attachment__iteration__revision__document_id',flat=True).get(pk=job_id))
        require(user,'edit',doc)
        require(user,'preview',doc)
        job=PreviewJob.objects.select_for_update(of=('self',)).select_related('attachment__blob','attachment__iteration__revision__document').get(pk=job_id)
        if job.status not in {'FAILED','CANCELLED'}: raise Conflict('此转换任务无需重试')
        if not visible_iteration(user,job.attachment.iteration): raise Forbidden()
        revision=active_revision(doc)
        if revision.status!='DRAFT' or revision.head_id!=job.attachment.iteration_id:
            raise Conflict('只能重新处理本图当前工作草稿')
        if Snapshot.objects.filter(iteration=job.attachment.iteration).exists(): raise Conflict('已送审的预览证据不能重生成')
        if job.source_hash!=job.attachment.blob.sha256 or job.attachment.blob.size>settings.MAX_FILE_BYTES:
            raise Conflict('请核对源文件，过大的原件需提供配套轻量模型')
        verify(job.attachment.blob)
        previous_attempts=job.attempts
        reset_preview(job,user)
        user=actor(user)
        if not can(user,'edit',doc) or not can(user,'preview',doc) or not can(user,'view',doc):raise Forbidden()
        audit(user,'preview.retry',doc.pk,job=job.pk,previous_attempts=previous_attempts)
    return {'ok':True}

@api()
def release_package(request,release_id):
    from .package_access import document
    _,r=document(request.user,release_id);doc=r.revision.document
    with io.BytesIO() as data:
        with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
            for a in r.snapshot.iteration.attachments.select_related('blob'):
                verify(a.blob);z.write(path_for(a.blob),a.path)
            verify(r.manifest_blob);z.write(path_for(r.manifest_blob),'_edm/release-manifest.json')
        content=data.getvalue()
    fresh,_=document(request.user,release_id)
    response=HttpResponse(content,content_type='application/zip')
    response['Content-Disposition']=f'attachment; filename*=UTF-8\'\'{quote(doc.code+"-"+r.revision.label+".zip")}'
    audit(fresh,'release.export',doc.pk,release=str(r.pk))
    return response

@api()
def audit_view(request):
    from .audit_queries import results
    return results(request.user,request.GET)

@api(('GET','POST'))
def grants_view(request):
    from .grant_guard import grant_actor
    with grant_actor(request.user) as actor:
        if request.method=='POST':
            data=body(request)
            if data.get('operation')=='revoke':
                g=Grant.objects.select_for_update().get(pk=int(data['id']))
                if g.active:
                    g.active=False;g.save(update_fields=['active']);audit(actor,'grant.revoke',g.pk)
                return {'ok':True}
            scope=Scope.objects.get(pk=int(data['scope_id'])) if data.get('scope_id') else None
            doc=Document.objects.get(pk=data['document_id']) if data.get('document_id') else None
            if bool(scope)==bool(doc): raise ValueError('请选择一个授权范围或对象')
            actions=data['actions']
            if not isinstance(actions,list) or not actions or not set(actions)<=set().union(*ROLES.values())|{'*'}: raise ValueError('授权动作无效')
            if not str(data.get('reason','')).strip(): raise ValueError('授权原因必填')
            expires=data.get('expires')
            if expires:
                from django.utils.dateparse import parse_datetime
                expires=parse_datetime(expires)
                if not expires or timezone.is_naive(expires) or expires<=timezone.now(): raise ValueError('授权到期时间须为未来的带时区时间')
            g=Grant.objects.create(group_id=int(data['group_id']),scope=scope,document=doc,actions=actions,
                deny=bool(data.get('deny')),expires=expires,approved_by=actor,reason=str(data['reason'])[:300])
            audit(actor,'grant.create',g.pk,scope=scope.pk if scope else None,document=str(doc.pk) if doc else None,actions=actions,deny=g.deny)
            return {'id':g.pk}
        return {'items':list(Grant.objects.values('id','group__name','scope__name','document_id','actions','deny','active','expires','reason')),
            'groups':list(Group.objects.values('id','name')),'scopes':list(Scope.objects.values('id','name')),
            'users':__import__('edm.core.administration',fromlist=['user_rows']).user_rows(),
            'departments':list(Department.objects.values('id','name','company_id','group_id')),
            'projects':list(Project.objects.values('id','name','group_id'))}

@api(('POST',))
def membership(request):
    from .administration import membership as change_membership
    change_membership(request.user,body(request))
    return {'ok':True}

@api(('POST',))
def import_view(request):
    data=body(request)
    if data.get('operation') not in {'preview','commit'}:raise ValueError('请选择预演或提交')
    return import_manifest(request.user,data.get('key',''),data.get('rows'),data['operation']=='commit',data.get('receipt'))

@api(('POST',))
def void_view(request,request_id):
    data=body(request);obj=decide_void(request.user,request_id,data.get('approve'),data.get('comment',''))
    return {'status':obj.status}

@api(auth=False)
def health(request):
    try:
        with connection.cursor() as c: c.execute('SELECT 1')
        import shutil
        free=shutil.disk_usage(settings.RUNTIME).free
        pending=PreviewJob.objects.filter(status__in=['PENDING','RUNNING']).count()
        return {'status':'ok','database':True,'disk_free_bytes':free,'pending_previews':pending,'maintenance':(settings.RUNTIME/'maintenance.lock').exists()}
    except Exception: return JsonResponse({'status':'unhealthy'},status=503)

def index(request):
    p=settings.BASE_DIR/'web'/'dist'/'index.html'
    if not p.exists(): return HttpResponse('请先运行 npm run build',status=503)
    response=HttpResponse(p.read_text(encoding='utf-8'),content_type='text/html; charset=utf-8')
    response['Cache-Control']='no-store'
    response['Content-Security-Policy']="default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; font-src 'self' data: blob:; img-src 'self' data: blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; frame-ancestors 'self'"
    return response

def asset(request,path):
    root=(settings.BASE_DIR/'web'/'dist').resolve();p=(root/path).resolve()
    if not p.is_relative_to(root) or not p.is_file(): return HttpResponse(status=404)
    mime={'.js':'application/javascript','.mjs':'application/javascript','.css':'text/css','.wasm':'application/wasm',
          '.ttf':'font/ttf','.otf':'font/otf','.woff':'font/woff','.woff2':'font/woff2'}.get(p.suffix.lower())
    return FileResponse(open(p,'rb'),content_type=mime or mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
