import uuid
from functools import reduce
from django.db import models
from django.contrib.postgres.indexes import GinIndex
from django.utils import timezone
from django.contrib.auth.models import User, Group

class Company(models.Model):
    name = models.CharField(max_length=100, unique=True)

class Department(models.Model):
    name = models.CharField(max_length=80)
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    group = models.OneToOneField(Group, on_delete=models.PROTECT)

class Project(models.Model):
    name = models.CharField(max_length=100)
    group = models.OneToOneField(Group, on_delete=models.PROTECT)

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.PROTECT)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, null=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True)
    role = models.CharField(max_length=30)
    must_change_password = models.BooleanField(default=False)

class Favorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    document = models.ForeignKey('Document', on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','document'], name='favorite_user_document')]

class RecentDocument(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    document = models.ForeignKey('Document', on_delete=models.CASCADE)
    opened_at = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','document'], name='recent_user_document')]
        indexes = [models.Index(fields=['user','-opened_at'], name='recent_user_opened')]

class DocumentWatch(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    document = models.ForeignKey('Document', on_delete=models.CASCADE, related_name='watches')
    start_after_id = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','document'], name='watch_user_document')]

class DocumentNotice(models.Model):
    release = models.ForeignKey('Release', on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, choices=[('RELEASED','正式发布'),('VOID','正式版作废')])
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['release','kind'], name='notice_release_kind'),
                       models.CheckConstraint(condition=models.Q(kind__in=['RELEASED','VOID']), name='notice_valid_kind')]

class DocumentNoticeRead(models.Model):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    notice = models.ForeignKey(DocumentNotice, on_delete=models.PROTECT)
    read_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','notice'], name='notice_read_user_notice')]

class SavedSearch(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=80)
    parameters = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','name'], name='saved_search_user_name')]

class IssueSavedFilter(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    name = models.CharField(max_length=80)
    parameters = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True)
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user','name'], condition=models.Q(deleted_at=None), name='issue_filter_active_name'),
            models.CheckConstraint(condition=models.Q(version__gte=1), name='issue_filter_positive_version')]

class DocumentCollection(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','name'], name='collection_user_name')]

class CollectionEntry(models.Model):
    collection = models.ForeignKey(DocumentCollection, on_delete=models.CASCADE, related_name='entries')
    iteration = models.ForeignKey('Iteration', on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['collection','iteration'], name='collection_iteration'),
                       models.UniqueConstraint(fields=['collection','position'], name='collection_position')]

class TeamSearch(models.Model):
    group = models.ForeignKey(Group, on_delete=models.PROTECT)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    parameters = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    updated_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['group','name'], name='team_search_group_name')]

class DrawingComment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attachment = models.ForeignKey('Attachment', on_delete=models.PROTECT)
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    source_hash = models.CharField(max_length=64)
    page = models.PositiveIntegerField()
    x = models.FloatField()
    y = models.FloatField()
    text = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

class DrawingCommentEvent(models.Model):
    comment = models.ForeignKey(DrawingComment, on_delete=models.PROTECT, related_name='events')
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=10)
    text = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)


REMINDER_TARGET_FIELDS=('approval','change','manufacturing_review','rework','stop','document_void','engineering_void')

class FlowReminder(models.Model):
    sender = models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    recipient = models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    approval = models.ForeignKey('Approval',on_delete=models.PROTECT,null=True)
    change = models.ForeignKey('engineering.ChangeSet',on_delete=models.PROTECT,null=True)
    manufacturing_review = models.ForeignKey('manufacturing.PlanReview',on_delete=models.PROTECT,null=True)
    rework = models.ForeignKey('manufacturing.ReworkRequest',on_delete=models.PROTECT,null=True)
    stop = models.ForeignKey('manufacturing.StopRequest',on_delete=models.PROTECT,null=True)
    document_void = models.ForeignKey('VoidRequest',on_delete=models.PROTECT,null=True)
    engineering_void = models.ForeignKey('engineering.EngineeringVoid',on_delete=models.PROTECT,null=True)
    assignment_version = models.PositiveIntegerField(default=0)
    key = models.CharField(max_length=100)
    source_hash = models.CharField(max_length=64)
    stage = models.CharField(max_length=20)
    comment = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['sender','key'],name='flow_reminder_sender_key'),
            models.CheckConstraint(condition=reduce(lambda a,b:a|b,[models.Q(**{name+'__isnull':name!=target for name in REMINDER_TARGET_FIELDS}) for target in REMINDER_TARGET_FIELDS]),name='flow_reminder_target'),
            models.CheckConstraint(condition=models.Q(assignment_version__lte=20),name='flow_reminder_assignment'),
            models.CheckConstraint(condition=models.Q(stage__in=['REVIEW','APPROVAL','APPROVED']),name='flow_reminder_stage')]
        indexes = [models.Index(fields=['recipient','read_at','created_at'],name='flow_reminder_inbox'),
                   models.Index(fields=['sender','created_at'],name='flow_reminder_sender')]

class Scope(models.Model):
    name = models.CharField(max_length=100)
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True)
    private = models.BooleanField(default=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, null=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True)

class Document(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    namespace = models.CharField(max_length=40, default='RT')
    code = models.CharField(max_length=100)
    title = models.CharField(max_length=200)
    legacy_code = models.CharField(max_length=100, blank=True)
    category = models.CharField(max_length=80, default='机械零件')
    owner = models.ForeignKey(Company, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    origin = models.JSONField(default=dict)
    verification = models.CharField(max_length=20,default='NEW')
    version = models.PositiveIntegerField(default=0)
    lock_owner = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name='+')
    lock_token = models.UUIDField(null=True)
    lock_until = models.DateTimeField(null=True)
    current_release = models.ForeignKey('Release', on_delete=models.PROTECT, null=True, related_name='+')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['namespace','code'], name='permanent_document_number')]
        indexes = [models.Index(fields=['created_at'],name='doc_created_query'),models.Index(fields=['category','created_at'],name='doc_category_created')]

class Grant(models.Model):
    group = models.ForeignKey(Group, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT, null=True)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, null=True)
    actions = models.JSONField(default=list)
    deny = models.BooleanField(default=False)
    expires = models.DateTimeField(null=True)
    active = models.BooleanField(default=True)
    approved_by = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=300)

class NumberSequence(models.Model):
    namespace = models.CharField(primary_key=True, max_length=40)
    value = models.PositiveIntegerField(default=0)

class Revision(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name='revisions')
    number = models.PositiveIntegerField()
    label = models.CharField(max_length=20)
    status = models.CharField(max_length=20, default='DRAFT')
    head = models.ForeignKey('Iteration', on_delete=models.PROTECT, null=True, related_name='+')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['document','number'], name='revision_number')]

class Iteration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, related_name='iterations')
    number = models.PositiveIntegerField()
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=500)
    metadata = models.JSONField(default=dict)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['revision','number'], name='iteration_number')]

class Blob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

class Attachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    iteration = models.ForeignKey(Iteration, on_delete=models.PROTECT, related_name='attachments')
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT)
    name = models.CharField(max_length=240)
    path = models.CharField(max_length=500)
    role = models.CharField(max_length=30)
    pairing_note = models.CharField(max_length=300, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['iteration','path'], name='iteration_path')]

class PreviewJob(models.Model):
    attachment = models.OneToOneField(Attachment, on_delete=models.PROTECT, related_name='preview')
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT)
    source_hash = models.CharField(max_length=64)
    converter = models.CharField(max_length=100)
    status = models.CharField(max_length=20, default='PENDING')
    output = models.ForeignKey(Blob, on_delete=models.PROTECT, null=True)
    tree = models.JSONField(default=dict)
    error = models.CharField(max_length=500, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    token = models.UUIDField(null=True)
    next_attempt = models.DateTimeField(null=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=32, blank=True, default='')
    reused = models.BooleanField(default=False)

class Snapshot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    iteration = models.ForeignKey(Iteration, on_delete=models.PROTECT)
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

class Approval(models.Model):
    snapshot = models.OneToOneField(Snapshot, on_delete=models.PROTECT)
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    approver = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    status = models.CharField(max_length=20, default='REVIEW')
    template_version = models.CharField(max_length=40, default='RT-M1-2stage-v1')

class ApprovalSignRequirement(models.Model):
    approval=models.ForeignKey(Approval,on_delete=models.PROTECT,related_name='sign_requirements')
    signer=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    assigned_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    snapshot_hash=models.CharField(max_length=64)
    reason=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=['approval','signer'],name='approval_named_signer_once')]

class ApprovalEndorsement(models.Model):
    requirement=models.OneToOneField(ApprovalSignRequirement,on_delete=models.PROTECT,related_name='vote')
    actor=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    result=models.CharField(max_length=10)
    comment=models.CharField(max_length=500)
    created_at=models.DateTimeField(auto_now_add=True)

class ApprovalDelegation(models.Model):
    approval=models.ForeignKey(Approval,on_delete=models.PROTECT,related_name='delegations')
    stage=models.CharField(max_length=10)
    assignment_version=models.PositiveIntegerField()
    principal=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    delegate=models.ForeignKey(User,on_delete=models.PROTECT,null=True,related_name='+')
    starts_at=models.DateTimeField(null=True)
    ends_at=models.DateTimeField(null=True)
    reason=models.CharField(max_length=500)
    snapshot_hash=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)

class DrawingApprovalDeadline(models.Model):
    approval = models.ForeignKey(Approval, on_delete=models.PROTECT, related_name='deadline_events')
    stage = models.CharField(max_length=10)
    due_on = models.DateField(null=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(stage__in=['REVIEW','APPROVAL']), name='drawing_approval_deadline_stage')]
        indexes = [models.Index(fields=['approval','stage','-id'], name='drawing_approval_latest_due')]


class DrawingApprovalDueNotice(models.Model):
    deadline = models.ForeignKey(DrawingApprovalDeadline, on_delete=models.PROTECT)
    recipient = models.ForeignKey(User, on_delete=models.PROTECT)
    assignment_version = models.PositiveSmallIntegerField()
    reminder_on = models.DateField()
    created_at = models.DateTimeField()
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['deadline','assignment_version','reminder_on'], name='drawing_approval_due_daily'),
            models.CheckConstraint(condition=models.Q(read_at__isnull=True) | models.Q(read_at__gte=models.F('created_at')), name='drawing_approval_due_read_time'),
        ]
        indexes = [models.Index(fields=['recipient','read_at','id'], name='drawing_approval_due_inbox')]


class FlowHandover(models.Model):
    """Append-only assignment changes; original participants and snapshots stay fixed."""
    approval = models.ForeignKey(Approval, on_delete=models.PROTECT, null=True, related_name='handovers')
    change = models.ForeignKey('engineering.ChangeSet', on_delete=models.PROTECT, null=True, related_name='handovers')
    sequence = models.PositiveSmallIntegerField()
    stage = models.CharField(max_length=20)
    source_hash = models.CharField(max_length=64)
    from_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    to_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    reason = models.CharField(max_length=500)
    key = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['actor','key'], name='handover_actor_key'),
            models.UniqueConstraint(fields=['approval','sequence'], name='handover_approval_sequence'),
            models.UniqueConstraint(fields=['change','sequence'], name='handover_change_sequence'),
            models.CheckConstraint(condition=(models.Q(approval__isnull=False,change__isnull=True)|models.Q(approval__isnull=True,change__isnull=False)), name='handover_one_flow'),
            models.CheckConstraint(condition=models.Q(stage__in=['REVIEW','APPROVAL']), name='handover_stage'),
            models.CheckConstraint(condition=models.Q(sequence__gte=1,sequence__lte=20), name='handover_sequence_limit'),
            models.CheckConstraint(condition=~models.Q(from_user=models.F('to_user')), name='handover_different_user'),
        ]

class Decision(models.Model):
    approval = models.ForeignKey(Approval, on_delete=models.PROTECT, related_name='decisions')
    stage = models.CharField(max_length=20)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    result = models.CharField(max_length=20)
    comment = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['approval','stage'], name='one_decision_per_stage')]

class Release(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    snapshot = models.OneToOneField(Snapshot, on_delete=models.PROTECT)
    revision = models.OneToOneField(Revision, on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    previous = models.ForeignKey('self', on_delete=models.PROTECT, null=True)
    manifest_blob = models.ForeignKey(Blob, on_delete=models.PROTECT)

class AuditEvent(models.Model):
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=70)
    object_id = models.CharField(max_length=100, blank=True)
    result = models.CharField(max_length=30, default='ok')
    detail = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes=[models.Index(fields=['created_at'],name='audit_created_query'),
            models.Index(fields=['actor','created_at'],name='audit_actor_created'),
            models.Index(fields=['object_id','created_at'],name='audit_object_created')]

class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    failures = models.PositiveIntegerField(default=0)
    until = models.DateTimeField(null=True)

class ImportBatch(models.Model):
    key = models.CharField(max_length=100, unique=True)
    digest = models.CharField(max_length=64)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    result = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

class VoidRequest(models.Model):
    release = models.ForeignKey(Release,on_delete=models.PROTECT)
    requester = models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    approver = models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=20,default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)

class DocumentVoidDecision(models.Model):
    request = models.OneToOneField(VoidRequest, on_delete=models.PROTECT, related_name='decision')
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    approve = models.BooleanField()
    comment = models.CharField(max_length=500)
    source_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

class VoidHandover(models.Model):
    document_request = models.ForeignKey(VoidRequest, on_delete=models.PROTECT, null=True, related_name='handovers')
    engineering_request = models.ForeignKey('engineering.EngineeringVoid', on_delete=models.PROTECT, null=True, related_name='handovers')
    sequence = models.PositiveIntegerField()
    source_hash = models.CharField(max_length=64)
    from_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    to_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    reason = models.CharField(max_length=500)
    key = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(document_request__isnull=False, engineering_request__isnull=True)|models.Q(document_request__isnull=True, engineering_request__isnull=False)), name='void_handover_target'),
            models.CheckConstraint(condition=models.Q(sequence__gte=1,sequence__lte=20), name='void_handover_sequence'),
            models.CheckConstraint(condition=~models.Q(from_user=models.F('to_user')), name='void_handover_distinct'),
            models.UniqueConstraint(fields=['document_request','sequence'], name='void_handover_document_sequence'),
            models.UniqueConstraint(fields=['engineering_request','sequence'], name='void_handover_engineering_sequence'),
            models.UniqueConstraint(fields=['actor','key'], name='void_handover_actor_key')]

class ConfigurationRevision(models.Model):
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=80)
    number = models.PositiveIntegerField()
    content = models.JSONField()
    sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['kind','key','number'], name='configuration_revision_identity')]

class Configuration(models.Model):
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=80)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=0)
    head = models.ForeignKey(ConfigurationRevision, on_delete=models.PROTECT, null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['kind','key'], name='configuration_identity')]

class NumberAllocation(models.Model):
    kind = models.CharField(max_length=20)
    namespace = models.CharField(max_length=40)
    value = models.PositiveBigIntegerField()
    code = models.CharField(max_length=100)
    rule = models.ForeignKey(ConfigurationRevision, on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['kind','namespace','code'], name='number_allocation_code'),
            models.UniqueConstraint(fields=['kind','namespace','value'], name='number_allocation_sequence')]

class MigrationJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    key = models.CharField(max_length=100)
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['actor','key'], name='migration_actor_key')]

class MigrationRow(models.Model):
    job = models.ForeignKey(MigrationJob, on_delete=models.PROTECT, related_name='rows')
    position = models.PositiveIntegerField()
    source = models.JSONField()
    document = models.OneToOneField(Document, on_delete=models.PROTECT, null=True, related_name='migration_row')
    iteration = models.OneToOneField(Iteration, on_delete=models.PROTECT, null=True, related_name='migration_row')
    status = models.CharField(max_length=20, default='PLANNED')
    error = models.CharField(max_length=500, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['job','position'], name='migration_row_identity')]

class UploadSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    key = models.CharField(max_length=100)
    version = models.PositiveIntegerField()
    lock_token = models.UUIDField()
    source_head = models.ForeignKey(Iteration, on_delete=models.PROTECT, null=True, related_name='+')
    manifest = models.JSONField()
    template = models.JSONField()
    attributes = models.JSONField(default=dict)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=20, default='OPEN')
    receipt = models.OneToOneField(Iteration, on_delete=models.PROTECT, null=True, related_name='upload_receipt')
    migration_row = models.ForeignKey(MigrationRow, on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['actor','key'], name='upload_actor_key')]

class DrawingIssue(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    release=models.ForeignKey(Release,on_delete=models.PROTECT,related_name='drawing_issues')
    creator=models.ForeignKey(User,on_delete=models.PROTECT,related_name='reported_drawing_issues')
    assignee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='initial_drawing_issues')
    title=models.CharField(max_length=160)
    description=models.CharField(max_length=4000)
    priority=models.CharField(max_length=10,choices=[('NORMAL','一般'),('HIGH','优先')],default='NORMAL')
    due_date=models.DateField(null=True)
    key=models.UUIDField()
    request_hash=models.CharField(max_length=64)
    placement=models.JSONField(default=dict)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['creator','key'],name='drawing_issue_creation_key')]
        indexes=[models.Index(fields=['creator','created_at'],name='drawing_issue_creator_idx')]


class DrawingIssueEvent(models.Model):
    issue=models.ForeignKey(DrawingIssue,on_delete=models.PROTECT,related_name='events')
    sequence=models.PositiveIntegerField()
    actor=models.ForeignKey(User,on_delete=models.PROTECT)
    key=models.UUIDField()
    request_hash=models.CharField(max_length=64)
    action=models.CharField(max_length=12)
    text=models.CharField(max_length=4000)
    state=models.CharField(max_length=12)
    assignee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='+')
    due_date=models.DateField(null=True)
    created_at=models.DateTimeField(auto_now_add=True)
    resolution_release=models.ForeignKey(Release,on_delete=models.PROTECT,null=True,related_name='issue_resolutions')
    resolution_sha256=models.CharField(max_length=64,blank=True,default='')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['issue','sequence'],name='drawing_issue_event_sequence'),
                     models.UniqueConstraint(fields=['issue','actor','key'],name='drawing_issue_event_key')]


class DrawingIssueEvidence(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    event=models.OneToOneField(DrawingIssueEvent,on_delete=models.PROTECT,related_name='evidence')
    blob=models.ForeignKey(Blob,on_delete=models.PROTECT)
    name=models.CharField(max_length=180)
    mime=models.CharField(max_length=30)


class DrawingIssueEvidenceWithdrawal(models.Model):
    evidence=models.OneToOneField(DrawingIssueEvidence,on_delete=models.PROTECT,related_name='withdrawal')
    event=models.OneToOneField(DrawingIssueEvent,on_delete=models.PROTECT,related_name='evidence_withdrawal')


class DrawingIssueChangeDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issue = models.ForeignKey('DrawingIssue', on_delete=models.PROTECT, related_name='change_drafts')
    event = models.OneToOneField('DrawingIssueEvent', on_delete=models.PROTECT, related_name='change_draft')
    change = models.OneToOneField('engineering.ChangeSet', on_delete=models.PROTECT, related_name='issue_origin')
    revision = models.ForeignKey('Revision', on_delete=models.PROTECT)
    iteration = models.ForeignKey('Iteration', on_delete=models.PROTECT)
    document_version = models.PositiveIntegerField()
    payload = models.JSONField()

class DrawingIssueChangeLink(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    issue=models.ForeignKey(DrawingIssue,on_delete=models.PROTECT,related_name='change_links')
    event=models.OneToOneField(DrawingIssueEvent,on_delete=models.PROTECT,related_name='change_link')
    snapshot=models.ForeignKey('engineering.EngineeringSnapshot',on_delete=models.PROTECT,related_name='issue_links')
    snapshot_sha256=models.CharField(max_length=64)
    class Meta:
        indexes=[models.Index(fields=['issue','snapshot'],name='issue_change_source_idx')]


class DrawingIssueChangeWithdrawal(models.Model):
    link=models.OneToOneField(DrawingIssueChangeLink,on_delete=models.PROTECT,related_name='withdrawal')
    event=models.OneToOneField(DrawingIssueEvent,on_delete=models.PROTECT,related_name='change_withdrawal')


class DrawingIssueWatch(models.Model):
    issue=models.ForeignKey(DrawingIssue,on_delete=models.PROTECT,related_name='watches')
    user=models.ForeignKey(User,on_delete=models.PROTECT,related_name='drawing_issue_watches')
    key=models.UUIDField()
    after_sequence=models.PositiveIntegerField()
    created_at=models.DateTimeField(auto_now_add=True)
    stopped_at=models.DateTimeField(null=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['issue','user'],condition=models.Q(stopped_at__isnull=True),name='issue_watch_active_unique'),
            models.UniqueConstraint(fields=['user','key'],name='issue_watch_request_key'),
            models.CheckConstraint(condition=models.Q(after_sequence__lte=200),name='issue_watch_sequence_limit'),
            models.CheckConstraint(condition=models.Q(stopped_at__isnull=True)|models.Q(stopped_at__gte=models.F('created_at')),name='issue_watch_stop_time')]


class DrawingIssueNotice(models.Model):
    issue=models.ForeignKey(DrawingIssue,on_delete=models.PROTECT,related_name='notices')
    event=models.ForeignKey(DrawingIssueEvent,on_delete=models.PROTECT,null=True,related_name='notices')
    sequence=models.PositiveIntegerField()
    recipient=models.ForeignKey(User,on_delete=models.PROTECT,related_name='drawing_issue_notices')
    created_at=models.DateTimeField(auto_now_add=True)
    read_at=models.DateTimeField(null=True)
    watch=models.ForeignKey(DrawingIssueWatch,on_delete=models.PROTECT,null=True,related_name='notices')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['issue','sequence','recipient'],name='issue_notice_recipient_source'),
            models.CheckConstraint(condition=(models.Q(sequence=0,event__isnull=True)|models.Q(sequence__gte=1,sequence__lte=200,event__isnull=False)),name='issue_notice_source_kind'),
            models.CheckConstraint(condition=models.Q(read_at__isnull=True)|models.Q(read_at__gte=models.F('created_at')),name='issue_notice_read_time')]
        indexes=[models.Index(fields=['recipient','read_at','id'],name='issue_notice_inbox_idx')]


class DrawingIssueDueNotice(models.Model):
    issue = models.ForeignKey(DrawingIssue, on_delete=models.PROTECT, related_name='due_notices')
    event = models.ForeignKey(DrawingIssueEvent, on_delete=models.PROTECT, null=True, related_name='due_notices')
    sequence = models.PositiveIntegerField()
    phase_sequence = models.PositiveIntegerField()
    recipient = models.ForeignKey(User, on_delete=models.PROTECT, related_name='drawing_issue_due_notices')
    assignee = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    state = models.CharField(max_length=12)
    due_date = models.DateField()
    reminder_on = models.DateField()
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['issue', 'reminder_on'], name='issue_due_daily_unique'),
            models.CheckConstraint(condition=models.Q(state__in=['OPEN', 'IN_PROGRESS', 'RESOLVED']), name='issue_due_state'),
            models.CheckConstraint(condition=(models.Q(sequence=0, event__isnull=True) | models.Q(sequence__gte=1, sequence__lte=200, event__isnull=False)), name='issue_due_source_kind'),
            models.CheckConstraint(condition=models.Q(phase_sequence__lte=models.F('sequence')), name='issue_due_phase_sequence'),
            models.CheckConstraint(condition=models.Q(due_date__lte=models.F('reminder_on')), name='issue_due_date'),
            models.CheckConstraint(condition=models.Q(read_at__isnull=True) | models.Q(read_at__gte=models.F('created_at')), name='issue_due_read_time'),
        ]
        indexes = [models.Index(fields=['recipient', 'read_at', 'id'], name='issue_due_inbox_idx')]


class UploadChunk(models.Model):
    session = models.ForeignKey(UploadSession, on_delete=models.PROTECT, related_name='chunks')
    file_index = models.PositiveIntegerField()
    offset = models.PositiveBigIntegerField()
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['session','file_index','offset'], name='upload_chunk_identity')]


class WorkerStatus(models.Model):
    """Mutable operational observations, never business or approval evidence."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    service = models.CharField(max_length=20)
    run_mode = models.CharField(max_length=10, default='service')
    host_key = models.CharField(max_length=64)
    pid = models.PositiveIntegerField()
    started_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    last_progress_at = models.DateTimeField(null=True)
    phase = models.CharField(max_length=20, default='idle')
    phase_started_at = models.DateTimeField(null=True)
    phase_deadline_at = models.DateTimeField(null=True)
    stopped_at = models.DateTimeField(null=True)
    last_error_code = models.CharField(max_length=40, blank=True)
    consecutive_errors = models.PositiveIntegerField(default=0)
    reminders = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=['service', '-started_at'], name='worker_service_started_idx'),
                   models.Index(fields=['service', 'host_key', '-started_at'], name='worker_local_started_idx')]
        constraints = [models.CheckConstraint(condition=models.Q(service__in=['preview', 'engineering', 'index']), name='worker_service_known'),
                       models.CheckConstraint(condition=models.Q(run_mode__in=['service', 'once']), name='worker_mode_known'),
                       models.CheckConstraint(condition=models.Q(phase__in=['idle', 'preview', 'drawing', 'erp', 'reminders', 'stopped', 'index']), name='worker_phase_known')]
class TextIndexFile(models.Model):
    """Rebuildable text derived only from the immutable attachment."""
    attachment = models.OneToOneField('Attachment',primary_key=True,on_delete=models.CASCADE,related_name='text_index')
    extractor = models.CharField(max_length=160)
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=20,db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(null=True)
    lease = models.UUIDField(null=True)
    units = models.PositiveIntegerField(default=0)
    omissions = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=32, blank=True, default='')
    progress = models.JSONField(default=dict)


class TextIndexUnit(models.Model):
    file = models.ForeignKey(TextIndexFile,on_delete=models.CASCADE,related_name='locations')
    position = models.PositiveIntegerField()
    location = models.JSONField()
    text = models.TextField()
    folded = models.TextField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=('file','position'),name='unique_index_text_position')]
        indexes = [GinIndex(fields=['folded'],name='idx_text_fold_trgm',opclasses=['gin_trgm_ops'])]


class TitleCapture(models.Model):
    """One mutable processing slot per sheet; accepted readings live in immutable TitleReview."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch_source = models.ForeignKey('TitleSetFile', on_delete=models.PROTECT, null=True, related_name='captures')
    attachment = models.ForeignKey(Attachment, on_delete=models.PROTECT, null=True, related_name='title_captures')
    source = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name='+')
    source_hash = models.CharField(max_length=64)
    filename = models.CharField(max_length=240)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    intake_scope = models.ForeignKey(Scope, on_delete=models.PROTECT, null=True)
    intake_key = models.UUIDField(null=True)
    page = models.PositiveIntegerField(default=1)
    generation = models.UUIDField(default=uuid.uuid4, editable=False)
    config = models.JSONField(default=dict)
    engine = models.CharField(max_length=160, blank=True, default='')
    status = models.CharField(max_length=14, default='PENDING')
    result = models.JSONField(default=dict)
    preview = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name='+', null=True)
    attempts = models.PositiveIntegerField(default=0)
    lease = models.UUIDField(null=True)
    due_at = models.DateTimeField(null=True)
    failure = models.CharField(max_length=32, default='', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=('status','due_at','updated'),name='title_pending_due')]
        constraints = [
            models.UniqueConstraint(fields=['attachment','page'],name='title_file_page'),
            models.UniqueConstraint(fields=['batch_source','page'],name='title_set_file_page'),
            models.UniqueConstraint(fields=['requested_by','intake_key'],name='title_intake_request'),
            models.CheckConstraint(condition=models.Q(page__gte=1,page__lte=300),name='title_page_valid'),
            models.CheckConstraint(condition=(
                models.Q(attachment__isnull=False,intake_scope__isnull=True,intake_key__isnull=True) |
                models.Q(attachment__isnull=True,intake_scope__isnull=False,intake_key__isnull=False)
            ),name='title_source_kind'),
            models.CheckConstraint(condition=(
                models.Q(status='RUNNING',lease__isnull=False,due_at__isnull=False) |
                models.Q(status__in=('PENDING','READY','FAILED','ACCEPTED','DISMISSED'),lease__isnull=True)
            ),name='title_queue_consistency'),
        ]


class TitleReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    capture = models.ForeignKey(TitleCapture, on_delete=models.PROTECT, related_name='reviews')
    generation = models.UUIDField()
    attachment = models.ForeignKey(Attachment, on_delete=models.PROTECT, related_name='title_reviews')
    target_generation = models.UUIDField()
    page = models.PositiveIntegerField()
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    evidence = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=('attachment','page','target_generation'),name='title_review_target')]
        constraints = [
            models.UniqueConstraint(fields=['capture','generation'],name='title_one_acceptance'),
            models.UniqueConstraint(fields=['actor','key'],name='title_one_receipt'),
        ]


class TitleLayout(models.Model):
    """Personal capture positions only. No page, business field value or candidate text."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User,on_delete=models.CASCADE)
    name = models.CharField(max_length=60)
    config = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner','name'],name='title_layout_name')]


class TitleStandard(models.Model):
    """Identity scoped to a company and exactly one library area, never a source image."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    creator = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=('company', 'scope'), name='title_standard_scope')]


class TitleStandardRevision(models.Model):
    standard = models.ForeignKey(TitleStandard, on_delete=models.PROTECT, related_name='revisions')
    number = models.PositiveIntegerField()
    content = models.JSONField()
    sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('standard','number'), name='title_std_rev'),
            models.UniqueConstraint(fields=('actor','key'), name='title_std_receipt'),
        ]


class TitleStandardAction(models.Model):
    """Append-only scope policy, frozen template requests and independent decisions."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10)
    policy_number = models.PositiveIntegerField(null=True)
    standard = models.ForeignKey(TitleStandard, on_delete=models.PROTECT, null=True)
    request = models.OneToOneField('self', on_delete=models.PROTECT, related_name='decision', null=True)
    revision = models.OneToOneField(TitleStandardRevision, on_delete=models.PROTECT, related_name='approval', null=True)
    content = models.JSONField()
    reason = models.CharField(max_length=500)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=('company','scope','kind','-created_at'),name='title_standard_inbox')]
        constraints = [
            models.UniqueConstraint(fields=('actor','key'),name='title_standard_command'),
            models.UniqueConstraint(fields=('company','scope','policy_number'),name='title_policy_number'),
            models.CheckConstraint(condition=models.Q(kind__in=('POLICY','SUBMIT','APPROVE','RETURN','WITHDRAW')),
                                   name='title_standard_action_type'),
        ]


class TitleSet(models.Model):
    """One person's working check of a fixed collection. A seal never releases a drawing."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.PROTECT)
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    scope = models.ForeignKey(Scope, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    rules = models.JSONField()
    config = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=12, default='OPEN')
    created_at = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=('owner','company','-updated'), name='title_sets_owner')]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=('OPEN','PAUSED','SEALED')), name='title_set_status')
        ]


class TitleSetFile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(TitleSet, on_delete=models.PROTECT, related_name='files')
    position = models.PositiveIntegerField()
    source = models.ForeignKey(Blob, on_delete=models.PROTECT)
    source_hash = models.CharField(max_length=64)
    filename = models.CharField(max_length=240)
    attachment = models.ForeignKey(Attachment, on_delete=models.PROTECT, null=True)
    intake = models.ForeignKey(TitleCapture, on_delete=models.PROTECT, null=True, related_name='set_references')
    pages = models.PositiveIntegerField(default=0)
    excluded = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('batch','position'), name='title_set_position'),
            models.CheckConstraint(condition=models.Q(pages__lte=300, position__gte=1), name='title_set_bounds'),
            models.CheckConstraint(condition=models.Q(attachment=None)|models.Q(intake=None), name='title_set_origin'),
        ]


class TitleSetRecord(models.Model):
    """One event per user mutation, including field corrections and the final frozen register."""
    batch = models.ForeignKey(TitleSet, on_delete=models.PROTECT, related_name='events')
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    capture = models.ForeignKey(TitleCapture, on_delete=models.PROTECT, null=True, related_name='set_events')
    generation = models.UUIDField(null=True)
    reason = models.CharField(max_length=500)
    payload = models.JSONField()
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('batch','number'), name='title_set_rev'),
            models.UniqueConstraint(fields=('actor','key'), name='title_set_receipt'),
            models.UniqueConstraint(fields=('batch','kind'), condition=models.Q(kind__in=('SEAL','DRAFT')), name='title_set_final'),
        ]
        indexes = [models.Index(fields=('capture','generation','-number'), name='title_set_edits')]


class TitlePageOrigin(models.Model):
    """A sealed physical source page can contribute only once, to precisely one derivative."""
    review = models.OneToOneField(TitleReview,primary_key=True,on_delete=models.PROTECT,related_name='page_origin')
    source_capture = models.OneToOneField(TitleCapture,on_delete=models.PROTECT,related_name='derived_page')
    seal = models.ForeignKey(TitleSetRecord,on_delete=models.PROTECT,related_name='derived_pages')
    attachment = models.ForeignKey(Attachment,on_delete=models.PROTECT,related_name='page_origins')
    page = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('attachment','page'), name='title_derived_page'),
            models.CheckConstraint(condition=models.Q(page__gte=1,page__lte=300), name='title_derived_page_number'),
        ]
