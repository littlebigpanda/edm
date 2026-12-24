"""Administrator information about derived text. No business metadata or index text is exposed."""
import hashlib
from datetime import timedelta

from django.core import signing
from django.db.models import Case, CharField, Count, F, Max, Q, Sum, Value, When
from django.utils import timezone

from .grant_guard import grant_actor
from .indexed_search import current_index, extension
from .models import Attachment, TextIndexFile
from .ocr_batches import reset_failed_pages
from .services import Conflict, audit, canonical

LIMIT = 50
SALT = 'edm.index.retry.v1'


def summary(now):
    """Counts cover every archived version, not the active head of an individual user."""
    files = Attachment.objects.filter(extension()).annotate(
        state=Case(When(current_index(), then=F('text_index__status')),
                   default=Value('PENDING'), output_field=CharField()))
    counts = {}
    waiting = terminal = ready_units = omitted = 0
    last = None
    for row in files.order_by().values('state').annotate(
            total=Count('pk'), updated=Max('text_index__updated'), units=Sum('text_index__units'),
            with_omissions=Count('pk', filter=~Q(text_index__omissions={})),
            retry=Count('pk', filter=Q(text_index__next_attempt__isnull=False))):
        state = row['state'] or 'PENDING'
        counts[state] = counts.get(state, 0) + row['total']
        if state == 'FAILED':
            waiting = row['retry']
            terminal = row['total'] - waiting
        if state == 'READY':
            ready_units = row['units'] or 0
            omitted = row['with_omissions']
        if state!='PENDING' and row['updated'] and (last is None or row['updated']>last):
            last = row['updated']
    expired = Attachment.objects.filter(extension(),current_index(),text_index__status='PROCESSING',
                                        text_index__next_attempt__lte=now).count()
    return {'counts':counts,'total':sum(counts.values()),'last_change':last,'searchable_units':ready_units,
            'with_omissions':omitted,'waiting_retry':waiting,'stopped':terminal,'expired':expired,'retry_limit':LIMIT}


def _batch(lock):
    candidates = Attachment.objects.filter(extension(), current_index(),
        text_index__status='FAILED',text_index__next_attempt__isnull=True,text_index__lease__isnull=True
    ).order_by('text_index__updated','pk')
    if lock:
        # Worker and manual single-file rebuild take the attachment lock first.
        candidates = candidates.select_for_update(of=('self',))
    ids = list(candidates.values_list('pk',flat=True)[:LIMIT])
    indexes = TextIndexFile.objects.filter(pk__in=ids,status='FAILED',next_attempt__isnull=True,lease__isnull=True)
    if lock:indexes = indexes.select_for_update()
    rows=list(indexes.order_by('pk'))
    if len(rows)!=len(ids):raise Conflict('索引状态已变化，请刷新后核对')
    fingerprint=hashlib.sha256(canonical([[str(r.pk),r.extractor,r.sha256,r.attempts,r.updated.isoformat()] for r in rows])).hexdigest()
    return rows,fingerprint


def retry(user,params):
    if not isinstance(params,dict) or params.get('operation') not in ('preview','confirm'):
        raise ValueError('请选择核对或确认重试')
    confirm=params['operation']=='confirm'
    with grant_actor(user) as administrator:
        rows,fingerprint=_batch(confirm)
        if not rows:raise Conflict('没有需要手动重试的失败项，请刷新状态')
        identity={'operator':administrator.pk,'batch':fingerprint}
        if not confirm:
            return {'count':len(rows),'token':signing.dumps(identity,salt=SALT)}
        reason=params.get('reason')
        if not isinstance(reason,str) or not 1<=len(reason.strip())<=300:
            raise ValueError('请填写 1—300 个字符的重试原因')
        try:
            proof=signing.loads(str(params.get('token','')),salt=SALT,max_age=900)
        except signing.BadSignature:
            raise Conflict('预览已失效，请重新核对') from None
        if proof!=identity:raise Conflict('操作者或失败批次已变化，请重新核对')
        now=timezone.now()
        for row in rows:
            # A transient extraction error is cached for up to 30 seconds.
            row.next_attempt=max(now,row.updated+timedelta(seconds=31))
            reset_failed_pages(row)
            row.attempts=0
            row.updated=now
        TextIndexFile.objects.bulk_update(rows,['attempts','next_attempt','updated','progress'])
        audit(administrator,'index.retry',fingerprint,count=len(rows),reason=reason.strip())
        return {'queued':len(rows)}
