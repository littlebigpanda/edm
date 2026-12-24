from datetime import timedelta
from django.http import FileResponse
from django.db import transaction
from django.utils import timezone
from . import backup_center as b
from .models import LoginAttempt
from .services import audit, Conflict
from .views import api, body


def confirm(user,data):
    with transaction.atomic():
        attempt,_=LoginAttempt.objects.select_for_update().get_or_create(key='backup-'+str(user.pk))
        now=timezone.now()
        if attempt.until and attempt.until>now:
            raise Conflict('密码验证次数过多，请五分钟后再试')
        if attempt.until:
            attempt.failures=0
            attempt.until=None
        password=data.get('password')
        if isinstance(password,str) and password and user.check_password(password):
            attempt.failures=0
            attempt.save()
            return
        attempt.failures+=1
        if attempt.failures>=5:
            attempt.until=now+timedelta(minutes=5)
        attempt.save()
        audit(user,'backup.confirm.failed')
    raise Conflict('请核对当前管理员的登录密码')


def change(user,data,upload=None):
    from . import backup_activity as activity
    if not isinstance(data,dict):
        raise ValueError('无效请求')
    op=data.get('action')
    key=data.get('point','')
    external=op in ('external_policy','external_lock','probe_target','enable_target','replica_off','replicate','scan_target','receive_target')
    if op not in {'monitor_storage','read_alerts','retry_backup','external_policy','external_lock','policy','lock','unlock','remove','discard','clear_export','replica_off',*b.ACTIONS} or op=='auto':
        raise ValueError('未支持的备份操作')
    if external or op in ('monitor_storage','retry_backup','activate','remove','repair','discard','export','import','unlock','selective','drill'):
        confirm(user,data)
    with b.LOCK:
        s=b.state()
        if s['job'] and op!='read_alerts':
            raise Conflict('已有任务正在执行，请等待完成')
        current=b.admin(user.pk)
        if current.password!=user.password:
            raise Conflict('账号信息已变更，请重新登录')
        user=current
        if op=='read_alerts':
            activity.update(s)
            activity.read(s,user,data.get('ids'))
        elif op=='monitor_storage':
            activity.select_storage(s,user,data.get('root'),data.get('revision'))
        elif op=='retry_backup':
            activity.retry(s,user,data.get('job_id'))
        elif external:
            from .backup_replica import configure
            configure(s,user,op,data)
        elif op=='policy':
            if data.get('revision')!=s['revision']:
                raise Conflict('设置已变化，请刷新后再保存')
            requested=data.get('policy')
            if isinstance(requested,dict) and 'mode' not in requested:
                requested={**requested,'mode':s['policy']['mode']}
            p=b.policy(requested)
            if p['time']!=s['policy']['time'] or not s['policy']['enabled']:
                s.update(enabled_at=b.now().isoformat(),retry=None)
            s.update(policy=p,revision=s['revision']+1)
            if not p['enabled']:
                s['retry']=None
            audit(user,'backup.policy','daily',**p)
        elif op=='clear_export':
            if (s.get('export') or {}).get('id')!=data.get('id') or not s.get('export'):
                raise Conflict('请刷新下载记录')
            audit(user,'backup.export.clear',s['export']['point'])
            from .backup_transfer import clear
            clear(s['export'])
            s['export']=None
        else:
            meta={}
            if op not in ('manual','import'):
                b.point(key)
                meta=s['points'].get(key,{})
            else:
                key=''
            if op in ('lock','unlock'):
                if meta.get('kind') not in ('manual','auto','import'):
                    raise Conflict('升级或切换保护点不可修改')
                meta['locked']=op=='lock'
                audit(user,'backup.'+op,key)
            elif op=='remove':
                if data.get('confirm')!=key:
                    raise Conflict('请输入完整备份编号')
                b.remove(s,key,user)
            else:
                if op in ('repair','activate','discard'):
                    stage=s.get('stage')
                    if not stage or stage['token']!=data.get('token') or stage['point']!=key:
                        raise Conflict('请先核对本次隔离结果')
                    if op=='activate' and (not stage['allowed'] or data.get('confirm')!=key):
                        raise Conflict('受保护数据存在差异或确认编号不符')
                if op=='discard':
                    from .backup_recovery import discard
                    audit(user,'backup.isolation.discard',key,token=stage['token'])
                    discard(stage)
                    s['stage']=None
                else:
                    if op=='restore' and s.get('stage'):
                        raise Conflict('请先处理上次隔离结果')
                    if op in ('restore','export','activate','repair','selective','drill') and (not meta.get('hash') or meta.get('bad')):
                        raise Conflict('请先校验此备份')
                    if op=='export' and s.get('export'):
                        raise Conflict('请先清除上一次生成的下载包')
                    method=b.mode(data.get('mode','full')) if op=='manual' else None
                    job=b.make_job(op,key,user,hash=meta.get('hash'),note=str(data.get('note','')).strip()[:80],mode=method,
                                   auth=user.get_session_auth_hash(),token=data.get('token') if op in ('repair','activate') else None)
                    if op=='selective':
                        from .backup_maintenance import selection
                        job['selection']=selection(data)
                    if op=='import':
                        if not upload or upload.size<=52:
                            raise ValueError('请选择完整备份文件')
                        b.ensure_space(upload.size*3)
                        with (b.directory('backup-center')/(job['id']+'.upload')).open('xb') as stream:
                            for chunk in upload.chunks():
                                stream.write(chunk)
                    audit(user,'backup.web.request',key,operation=op,job=job['id'],mode=method)
                    s['job']=job
        b.save(s)
        b.WAKE.set()
        return {'ok':True,'job':b.public(s['job'])}


@api(('GET','POST'))
def center(request):
    user=b.admin(request.user.pk)
    if request.method=='POST':
        if request.content_type=='multipart/form-data':
            return change(user,request.POST,request.FILES.get('file'))
        return change(user,body(request))
    from .backup_transfer import outstanding
    result=b.overview(user)
    result['upload']=outstanding(user)
    b.admin(user.pk)
    return result


@api()
def unread(request):
    from .backup_activity import notices
    user=b.admin(request.user.pk)
    result=notices(user)
    b.admin(user.pk)
    return result


@api(('POST',))
def download(request):
    data=body(request)
    user=b.admin(request.user.pk)
    confirm(user,data)
    with b.LOCK:
        export=b.state().get('export')
        if not export or export['id']!=data.get('id'):
            raise Conflict('下载包已变化，请刷新')
        audit(b.admin(user.pk),'backup.download',export['point'])
        from django.http import StreamingHttpResponse
        from .backup_transfer import export_path,v
        paths=v.members(export_path(export))
        response=StreamingHttpResponse(v.read_range(paths,0,export['size']),content_type='application/octet-stream')
        response['Content-Disposition']='attachment; filename="'+export['point']+'.edmbak"'
        response['Content-Length']=export['size']
        return response
