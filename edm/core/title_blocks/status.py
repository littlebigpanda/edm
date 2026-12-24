"""Aggregate only. Administrators do not receive original names, content or candidates."""
from django.conf import settings
from django.db.models import Count, F, Q, Min

from ..models import TitleCapture
from .schema import FAILURES
from .worker import timeout


def stats(now):
    jobs=TitleCapture.objects.filter(
        Q(attachment__isnull=True)|Q(attachment__iteration__revision__status='DRAFT',
            attachment__iteration__revision__head_id=F('attachment__iteration_id'))
    ).exclude(attachment__iteration__revision__document__verification__in=['DRAFT_WITHDRAWN','IMPORT_RETRACTED'])
    jobs=jobs.filter(Q(batch_source=None)|Q(batch_source__excluded=False,batch_source__batch__status='OPEN'))
    due=Q(status='PENDING')&(Q(due_at__isnull=True)|Q(due_at__lte=now))
    result=jobs.aggregate(
        waiting=Count('pk',filter=due),oldest=Min('updated',filter=due),
        running=Count('pk',filter=Q(status='RUNNING',due_at__gt=now)),
        expired=Count('pk',filter=Q(status='RUNNING',due_at__lte=now)),
        retry=Count('pk',filter=Q(status='PENDING',due_at__gt=now)),
        failed=Count('pk',filter=Q(status='FAILED')),
        ready=Count('pk',filter=Q(status='READY')))
    oldest=result.pop('oldest')
    result['oldest_seconds']=max(0,int((now-oldest).total_seconds())) if oldest else 0
    result['auto']=settings.EDM_TITLE_BLOCK_AUTO
    result['timeout']=timeout()
    result['failures']=[{'label':FAILURES.get(r['failure'],'其他读图异常'),'count':r['n']}
        for r in jobs.filter(status='FAILED').values('failure').annotate(n=Count('pk')).order_by('failure')]
    return result
