"""Engineering identities, immutable content iterations and atomic change baselines."""
import uuid
from django.db import models
from django.contrib.auth.models import User,Group
from django.utils import timezone
from edm.core.models import Company,Scope,Iteration as DocumentIteration,Revision as DocumentRevision,Approval,Attachment,Blob


class Item(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    namespace=models.CharField(max_length=40,default='RT')
    code=models.CharField(max_length=100)
    legacy_code=models.CharField(max_length=100,blank=True)
    owner=models.ForeignKey(Company,on_delete=models.PROTECT)
    scope=models.ForeignKey(Scope,on_delete=models.PROTECT)
    unit=models.CharField(max_length=20,default='pcs')
    kind=models.CharField(max_length=30,default='part')
    version=models.PositiveIntegerField(default=0)
    current_revision=models.ForeignKey('ItemRevision',on_delete=models.PROTECT,null=True,related_name='+')
    created_by=models.ForeignKey(User,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['namespace','code'],name='engineering_item_code')]


class ItemRevision(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    item=models.ForeignKey(Item,on_delete=models.PROTECT,related_name='revisions')
    number=models.PositiveIntegerField()
    label=models.CharField(max_length=20)
    configuration=models.CharField(max_length=100,default='Default')
    status=models.CharField(max_length=20,default='DRAFT')
    head=models.ForeignKey('ItemIteration',on_delete=models.PROTECT,null=True,related_name='+')
    class Meta:constraints=[models.UniqueConstraint(fields=['item','number'],name='engineering_item_revision')]


class ItemIteration(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    revision=models.ForeignKey(ItemRevision,on_delete=models.PROTECT,related_name='iterations')
    number=models.PositiveIntegerField()
    content=models.JSONField()
    author=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['revision','number'],name='engineering_item_iteration')]


class ItemDocumentLink(models.Model):
    iteration=models.ForeignKey(ItemIteration,on_delete=models.PROTECT,related_name='documents')
    document_iteration=models.ForeignKey(DocumentIteration,on_delete=models.PROTECT)
    role=models.CharField(max_length=30,default='primary')
    configuration=models.CharField(max_length=100,default='Default')
    class Meta:constraints=[models.UniqueConstraint(fields=['iteration','document_iteration','role','configuration'],name='engineering_document_link')]


class BOM(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    item=models.ForeignKey(Item,on_delete=models.PROTECT,related_name='boms')
    usage=models.CharField(max_length=20,default='EBOM')
    configuration=models.CharField(max_length=100,default='Default')
    version=models.PositiveIntegerField(default=0)
    current_revision=models.ForeignKey('BOMRevision',on_delete=models.PROTECT,null=True,related_name='+')
    created_by=models.ForeignKey(User,on_delete=models.PROTECT)
    class Meta:constraints=[models.UniqueConstraint(fields=['item','usage','configuration'],name='engineering_bom_identity')]


class BOMRevision(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    bom=models.ForeignKey(BOM,on_delete=models.PROTECT,related_name='revisions')
    item_revision=models.ForeignKey(ItemRevision,on_delete=models.PROTECT)
    number=models.PositiveIntegerField()
    label=models.CharField(max_length=20)
    status=models.CharField(max_length=20,default='DRAFT')
    head=models.ForeignKey('BOMIteration',on_delete=models.PROTECT,null=True,related_name='+')
    class Meta:constraints=[models.UniqueConstraint(fields=['bom','number'],name='engineering_bom_revision')]


class BOMIteration(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    revision=models.ForeignKey(BOMRevision,on_delete=models.PROTECT,related_name='iterations')
    number=models.PositiveIntegerField()
    parent_iteration=models.ForeignKey(ItemIteration,on_delete=models.PROTECT)
    base_quantity=models.DecimalField(max_digits=24,decimal_places=8,default=1)
    author=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['revision','number'],name='engineering_bom_iteration')]


class BOMLine(models.Model):
    iteration=models.ForeignKey(BOMIteration,on_delete=models.PROTECT,related_name='lines')
    position=models.CharField(max_length=40)
    child_iteration=models.ForeignKey(ItemIteration,on_delete=models.PROTECT)
    child_bom_iteration=models.ForeignKey(BOMIteration,on_delete=models.PROTECT,null=True,related_name='+')
    quantity=models.DecimalField(max_digits=24,decimal_places=8)
    unit=models.CharField(max_length=20)
    refdes=models.JSONField(default=list)
    notes=models.CharField(max_length=500,blank=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['iteration','position'],name='engineering_bom_position'),models.CheckConstraint(condition=models.Q(quantity__gt=0),name='engineering_positive_quantity')]


class EngineeringGrant(models.Model):
    group=models.ForeignKey(Group,on_delete=models.PROTECT)
    item=models.ForeignKey(Item,on_delete=models.PROTECT,null=True)
    bom=models.ForeignKey(BOM,on_delete=models.PROTECT,null=True)
    actions=models.JSONField(default=list)
    deny=models.BooleanField(default=False)
    active=models.BooleanField(default=True)
    expires=models.DateTimeField(null=True)
    approved_by=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=300)
    class Meta:constraints=[models.CheckConstraint(condition=(models.Q(item__isnull=False,bom__isnull=True)|models.Q(item__isnull=True,bom__isnull=False)),name='engineering_grant_target')]


class ChangeSet(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    title=models.CharField(max_length=200)
    reason=models.CharField(max_length=1000)
    status=models.CharField(max_length=20,default='DRAFT')
    version=models.PositiveIntegerField(default=0)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    reviewer=models.ForeignKey(User,on_delete=models.PROTECT,null=True,related_name='+')
    approver=models.ForeignKey(User,on_delete=models.PROTECT,null=True,related_name='+')
    test_only=models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)


class ChangeMember(models.Model):
    change=models.ForeignKey(ChangeSet,on_delete=models.PROTECT,related_name='members')
    item_revision=models.ForeignKey(ItemRevision,on_delete=models.PROTECT,null=True)
    bom_revision=models.ForeignKey(BOMRevision,on_delete=models.PROTECT,null=True)
    document_revision=models.ForeignKey(DocumentRevision,on_delete=models.PROTECT,null=True)
    class Meta:constraints=[models.CheckConstraint(condition=(models.Q(item_revision__isnull=False,bom_revision__isnull=True,document_revision__isnull=True)|models.Q(item_revision__isnull=True,bom_revision__isnull=False,document_revision__isnull=True)|models.Q(item_revision__isnull=True,bom_revision__isnull=True,document_revision__isnull=False)),name='engineering_change_member_target')]


class EngineeringSnapshot(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    change=models.OneToOneField(ChangeSet,on_delete=models.PROTECT,related_name='snapshot')
    manifest=models.JSONField()
    sha256=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)


class FrozenMember(models.Model):
    snapshot=models.ForeignKey(EngineeringSnapshot,on_delete=models.PROTECT,related_name='members')
    item_iteration=models.ForeignKey(ItemIteration,on_delete=models.PROTECT,null=True)
    bom_iteration=models.ForeignKey(BOMIteration,on_delete=models.PROTECT,null=True)
    class Meta:constraints=[models.CheckConstraint(condition=(models.Q(item_iteration__isnull=False,bom_iteration__isnull=True)|models.Q(item_iteration__isnull=True,bom_iteration__isnull=False)),name='engineering_frozen_target'),
        models.UniqueConstraint(fields=['snapshot','item_iteration'],name='engineering_frozen_item'),models.UniqueConstraint(fields=['snapshot','bom_iteration'],name='engineering_frozen_bom')]


class ChangeDocument(models.Model):
    change=models.ForeignKey(ChangeSet,on_delete=models.PROTECT,related_name='document_approvals')
    approval=models.OneToOneField(Approval,on_delete=models.PROTECT,related_name='change_binding')


class EngineeringDecision(models.Model):
    snapshot=models.ForeignKey(EngineeringSnapshot,on_delete=models.PROTECT,related_name='decisions')
    stage=models.CharField(max_length=20)
    result=models.CharField(max_length=20)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    comment=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['snapshot','stage'],name='engineering_one_decision')]


class EngineeringRelease(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    snapshot=models.OneToOneField(EngineeringSnapshot,on_delete=models.PROTECT)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    manifest_blob=models.ForeignKey(Blob,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)


class ChangeExecutionTask(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    snapshot=models.ForeignKey(EngineeringSnapshot,on_delete=models.PROTECT,related_name='execution_tasks')
    snapshot_sha256=models.CharField(max_length=64)
    title=models.CharField(max_length=160)
    instructions=models.CharField(max_length=2000)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    assignee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    due_on=models.DateField(null=True)
    key=models.UUIDField()
    request_sha256=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['created_by','key'],name='change_execution_create_key')]

class ChangeExecutionEvent(models.Model):
    task=models.ForeignKey(ChangeExecutionTask,on_delete=models.PROTECT,related_name='events')
    sequence=models.PositiveIntegerField()
    action=models.CharField(max_length=16)
    state=models.CharField(max_length=16)
    actor=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    assignee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    due_on=models.DateField(null=True)
    text=models.CharField(max_length=2000)
    key=models.UUIDField()
    request_sha256=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['task','sequence'],name='change_execution_sequence'),
            models.UniqueConstraint(fields=['actor','key'],name='change_execution_event_key'),
            models.CheckConstraint(condition=models.Q(sequence__gt=0,sequence__lte=200),name='change_execution_event_bound'),
            models.CheckConstraint(condition=models.Q(state__in=['OPEN','READY','ACCEPTED','CANCELLED']),name='change_execution_state'),
            models.CheckConstraint(condition=models.Q(action__in=['COMMENT','COMPLETE','ACCEPT','REOPEN','CANCEL','ASSIGN']),name='change_execution_action')]

class ExecutionNotice(models.Model):
    task=models.ForeignKey(ChangeExecutionTask,on_delete=models.PROTECT,related_name='notices')
    event=models.ForeignKey(ChangeExecutionEvent,on_delete=models.PROTECT,null=True,related_name='notices')
    sequence=models.PositiveIntegerField()
    kind=models.CharField(max_length=10)
    recipient=models.ForeignKey(User,on_delete=models.PROTECT)
    state=models.CharField(max_length=16)
    due_on=models.DateField(null=True)
    reminder_on=models.DateField(null=True)
    created_at=models.DateTimeField(default=timezone.now)
    read_at=models.DateTimeField(null=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['task','sequence','recipient'],condition=models.Q(kind='UPDATE'),name='execution_notice_update'),
            models.UniqueConstraint(fields=['task','reminder_on'],condition=models.Q(kind='DUE'),name='execution_notice_daily'),
            models.CheckConstraint(condition=(models.Q(kind='UPDATE',reminder_on__isnull=True)|models.Q(kind='DUE',reminder_on__isnull=False,due_on__isnull=False)),name='execution_notice_kind')]
        indexes=[models.Index(fields=['recipient','read_at','id'],name='execution_notice_inbox')]

class DependencyManifest(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    iteration=models.OneToOneField(ItemIteration,on_delete=models.PROTECT,related_name='dependency')
    root_attachment=models.ForeignKey(Attachment,on_delete=models.PROTECT)
    configuration=models.CharField(max_length=100,default='Default')
    content=models.JSONField()
    sha256=models.CharField(max_length=64)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT)


class DependencyValidation(models.Model):
    manifest=models.ForeignKey(DependencyManifest,on_delete=models.PROTECT,related_name='validations')
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    result=models.CharField(max_length=20)
    software=models.CharField(max_length=150)
    evidence=models.CharField(max_length=1000)
    test_only=models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)


class ExchangeBatch(models.Model):
    key=models.CharField(max_length=100,unique=True)
    digest=models.CharField(max_length=64)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    result=models.JSONField()
    created_at=models.DateTimeField(auto_now_add=True)


class EngineeringVoid(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    item_revision=models.ForeignKey(ItemRevision,on_delete=models.PROTECT,null=True)
    bom_revision=models.ForeignKey(BOMRevision,on_delete=models.PROTECT,null=True)
    requested_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    approver=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    reason=models.CharField(max_length=1000)
    impact=models.JSONField()
    sha256=models.CharField(max_length=64)
    status=models.CharField(max_length=20,default='REQUESTED')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.CheckConstraint(condition=(models.Q(item_revision__isnull=False,bom_revision__isnull=True)|models.Q(item_revision__isnull=True,bom_revision__isnull=False)),name='engineering_void_target')]


class VoidDecision(models.Model):
    request=models.OneToOneField(EngineeringVoid,on_delete=models.PROTECT)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    approve=models.BooleanField()
    comment=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)


class DrawingJob(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    attachment=models.ForeignKey(Attachment,on_delete=models.PROTECT)
    source_hash=models.CharField(max_length=64)
    layout=models.CharField(max_length=100,default='Model')
    converter=models.CharField(max_length=100,default='ezdxf-1.4.4-svg-v1')
    requested_by=models.ForeignKey(User,on_delete=models.PROTECT)
    status=models.CharField(max_length=20,default='PENDING')
    token=models.UUIDField(null=True)
    lease_until=models.DateTimeField(null=True)
    attempts=models.PositiveIntegerField(default=0)
    output=models.ForeignKey(Blob,on_delete=models.PROTECT,null=True)
    metadata=models.JSONField(default=dict)
    error=models.CharField(max_length=1000,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['attachment','layout','converter'],name='engineering_drawing_job')]


class Distribution(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    document_release=models.ForeignKey('core.Release',on_delete=models.PROTECT,null=True)
    engineering_release=models.ForeignKey(EngineeringRelease,on_delete=models.PROTECT,null=True)
    title=models.CharField(max_length=200)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=1000)
    expires=models.DateTimeField(null=True)
    status=models.CharField(max_length=20,default='ACTIVE')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.CheckConstraint(condition=(models.Q(document_release__isnull=False,engineering_release__isnull=True)|models.Q(document_release__isnull=True,engineering_release__isnull=False)),name='engineering_distribution_target')]


class DistributionExchange(models.Model):
    """One confirmed withdrawal per original. A replacement is a new, separate issue."""
    source = models.OneToOneField(Distribution, primary_key=True, on_delete=models.PROTECT,
                                   related_name='exchange')
    replacement = models.OneToOneField(Distribution, null=True, on_delete=models.PROTECT,
                                        related_name='incoming_exchange')
    audit = models.ForeignKey('core.AuditEvent', on_delete=models.PROTECT, related_name='distribution_exchanges')


class DistributionDeadline(models.Model):
    distribution=models.ForeignKey(Distribution,on_delete=models.PROTECT,related_name='deadline_events')
    number=models.PositiveIntegerField()
    stage=models.CharField(max_length=10)
    due_on=models.DateField(null=True)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=500)
    key=models.UUIDField()
    request_sha256=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['distribution','number'],name='distribution_deadline_number'),
                     models.UniqueConstraint(fields=['actor','key'],name='distribution_deadline_request'),
                     models.CheckConstraint(condition=models.Q(number__gt=0),name='distribution_deadline_positive'),
                     models.CheckConstraint(condition=models.Q(stage__in=['RECEIVED','RETURNED']),name='distribution_deadline_stage')]


class DistributionRecipient(models.Model):
    distribution=models.ForeignKey(Distribution,on_delete=models.PROTECT,related_name='recipients')
    user=models.ForeignKey(User,on_delete=models.PROTECT)
    class Meta:constraints=[models.UniqueConstraint(fields=['distribution','user'],name='engineering_distribution_recipient')]


class DistributionReminder(models.Model):
    distribution=models.ForeignKey(Distribution,on_delete=models.PROTECT,related_name='reminder_batches')
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.UUIDField()
    stage=models.CharField(max_length=10)
    deadline_version=models.PositiveIntegerField()
    due_on=models.DateField(null=True)
    comment=models.CharField(max_length=500)
    request_sha256=models.CharField(max_length=64)
    audit=models.OneToOneField('core.AuditEvent',on_delete=models.PROTECT,related_name='distribution_reminder')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['actor','key'],name='distribution_reminder_request'),
                     models.CheckConstraint(condition=models.Q(stage__in=['RECEIVED','RETURNED']),name='distribution_reminder_stage')]
        indexes=[models.Index(fields=['distribution','stage','created_at'],name='distribution_reminder_cooldown')]


class PaperCopy(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    serial=models.CharField(max_length=64,unique=True)
    member=models.ForeignKey(DistributionRecipient,on_delete=models.PROTECT,related_name='paper_copies')
    output=models.ForeignKey(Blob,on_delete=models.PROTECT)
    manifest=models.JSONField()
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.UUIDField()
    request_sha256=models.CharField(max_length=64)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['actor','key'],name='paper_issue_request')]


class PaperCopyEvent(models.Model):
    copy=models.ForeignKey(PaperCopy,on_delete=models.PROTECT,related_name='events')
    stage=models.CharField(max_length=12)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.UUIDField()
    request_sha256=models.CharField(max_length=64)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['actor','key'],name='paper_event_request'),
                     models.UniqueConstraint(fields=['copy','stage'],name='paper_event_once'),
                     models.CheckConstraint(condition=models.Q(stage__in=['ISSUED','SIGNED','RETURNED','CANCELLED']),name='paper_event_stage')]


class DrawingDistributionDueNotice(models.Model):
    member = models.ForeignKey(DistributionRecipient, on_delete=models.PROTECT, related_name='due_notices')
    deadline = models.ForeignKey(DistributionDeadline, on_delete=models.PROTECT)
    stage = models.CharField(max_length=10)
    reminder_on = models.DateField()
    created_at = models.DateTimeField()
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['member', 'stage', 'reminder_on'], name='drawing_dist_due_daily'),
            models.CheckConstraint(condition=models.Q(stage__in=['RECEIVED', 'RETURNED']), name='drawing_dist_due_stage'),
            models.CheckConstraint(condition=models.Q(read_at__isnull=True) | models.Q(read_at__gte=models.F('created_at')), name='drawing_dist_due_read_time'),
        ]


class DistributionReminderDelivery(models.Model):
    reminder=models.ForeignKey(DistributionReminder,on_delete=models.PROTECT,related_name='deliveries')
    recipient=models.ForeignKey(User,on_delete=models.PROTECT)
    read_at=models.DateTimeField(null=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['reminder','recipient'],name='distribution_reminder_recipient')]
        indexes=[models.Index(fields=['recipient','read_at'],name='distribution_reminder_unread')]


class Receipt(models.Model):
    distribution=models.ForeignKey(Distribution,on_delete=models.PROTECT,related_name='receipts')
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    stage=models.CharField(max_length=20)
    comment=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:constraints=[models.UniqueConstraint(fields=['distribution','actor','stage'],name='engineering_receipt_stage')]


class ControlledCopy(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    distribution=models.ForeignKey(Distribution,on_delete=models.PROTECT)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    output=models.ForeignKey(Blob,on_delete=models.PROTECT)
    manifest=models.JSONField()
    purpose=models.CharField(max_length=20,default='READ')
    created_at=models.DateTimeField(auto_now_add=True)


class CADNode(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    name=models.CharField(max_length=100)
    secret_hash=models.CharField(max_length=64)
    capabilities=models.JSONField(default=list)
    active=models.BooleanField(default=True)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)


class CADTask(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    node=models.ForeignKey(CADNode,on_delete=models.PROTECT)
    attachment=models.ForeignKey(Attachment,on_delete=models.PROTECT)
    source_hash=models.CharField(max_length=64)
    input_dependency=models.ForeignKey(DependencyManifest,on_delete=models.PROTECT,null=True,related_name='cad_tasks')
    input_manifest=models.JSONField(default=dict)
    input_sha256=models.CharField(max_length=64,blank=True)
    configuration=models.CharField(max_length=100,default='Default')
    operation=models.CharField(max_length=30,default='EXTRACT_REFERENCES')
    requested_by=models.ForeignKey(User,on_delete=models.PROTECT)
    status=models.CharField(max_length=20,default='PENDING')
    token=models.UUIDField(null=True)
    lease_until=models.DateTimeField(null=True)
    attempts=models.PositiveIntegerField(default=0)
    output=models.ForeignKey(Blob,on_delete=models.PROTECT,null=True)
    result=models.JSONField(default=dict)
    error=models.CharField(max_length=1000,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

class CADVerification(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    task=models.OneToOneField(CADTask,on_delete=models.PROTECT,related_name='verification')
    source_hash=models.CharField(max_length=64)
    output_hash=models.CharField(max_length=64)
    configuration=models.CharField(max_length=100)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    evidence=models.CharField(max_length=1000)
    checks=models.JSONField()
    created_at=models.DateTimeField(auto_now_add=True)

class CADVerificationRecall(models.Model):
    verification=models.OneToOneField(CADVerification,on_delete=models.PROTECT,related_name='recall')
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)

class CADAdoption(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    task=models.ForeignKey(CADTask,on_delete=models.PROTECT,related_name='adoptions')
    iteration=models.OneToOneField('core.Iteration',on_delete=models.PROTECT)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.CharField(max_length=100)
    path=models.CharField(max_length=240)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['actor','key'],name='cad_adoption_idempotency')]

class CADPropertyAdoption(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    task=models.ForeignKey(CADTask,on_delete=models.PROTECT,related_name='property_adoptions')
    iteration=models.OneToOneField('core.Iteration',on_delete=models.PROTECT)
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.CharField(max_length=100)
    mappings=models.JSONField()
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['actor','key'],name='cad_property_adoption_idempotency')]


class ERPDelivery(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    key=models.CharField(max_length=100,unique=True)
    release=models.ForeignKey(EngineeringRelease,on_delete=models.PROTECT)
    requested_by=models.ForeignKey(User,on_delete=models.PROTECT)
    mapping=models.JSONField()
    payload=models.ForeignKey(Blob,on_delete=models.PROTECT)
    sha256=models.CharField(max_length=64)
    destination=models.CharField(max_length=30,default='FILE_EXPORT')
    status=models.CharField(max_length=20,default='PENDING')
    attempts=models.PositiveIntegerField(default=0)
    token=models.UUIDField(null=True)
    lease_until=models.DateTimeField(null=True)
    external_id=models.CharField(max_length=100,blank=True)
    error=models.CharField(max_length=1000,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
