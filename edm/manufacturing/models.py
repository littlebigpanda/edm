"""Sample manufacturing rules, immutable reviews/releases and unit effectivity."""
import uuid
from django.db import models
from django.contrib.auth.models import User
from edm.core.models import Blob
from edm.engineering.models import Item, BOMIteration

class Plan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='manufacturing_plans')
    code = models.CharField(max_length=100)
    axis = models.CharField(max_length=10)
    sample_rules = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=0)
    head = models.ForeignKey('PlanIteration', on_delete=models.PROTECT, null=True, related_name='+')
    latest_release = models.ForeignKey('PlanRelease', on_delete=models.PROTECT, null=True, related_name='+')
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['item', 'code'], name='manufacturing_plan_identity'),
            models.CheckConstraint(condition=models.Q(axis__in=['LOT', 'SERIAL']), name='manufacturing_effectivity_axis'),
            models.CheckConstraint(condition=models.Q(sample_rules=True), name='manufacturing_sample_policy')]

class PlanIteration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name='iterations')
    number = models.PositiveIntegerField()
    source_bom = models.ForeignKey(BOMIteration, on_delete=models.PROTECT)
    content = models.JSONField()
    sha256 = models.CharField(max_length=64)
    reason = models.CharField(max_length=1000)
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['plan', 'number'], name='manufacturing_iteration_number')]

class PlanReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    iteration = models.OneToOneField(PlanIteration, on_delete=models.PROTECT, related_name='review')
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    approver = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    status = models.CharField(max_length=20, default='REVIEWING')
    created_at = models.DateTimeField(auto_now_add=True)

class PlanReference(models.Model):
    iteration = models.ForeignKey(PlanIteration, on_delete=models.PROTECT, related_name='references')
    item_iteration = models.ForeignKey('engineering.ItemIteration', on_delete=models.PROTECT, null=True, related_name='manufacturing_references')
    bom_iteration = models.ForeignKey(BOMIteration, on_delete=models.PROTECT, null=True, related_name='manufacturing_references')
    kind = models.CharField(max_length=20)
    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(item_iteration__isnull=False, bom_iteration__isnull=True) | models.Q(item_iteration__isnull=True, bom_iteration__isnull=False)), name='manufacturing_reference_target'),
            models.UniqueConstraint(fields=['iteration', 'item_iteration', 'kind'], name='manufacturing_fixed_item_reference'),
            models.UniqueConstraint(fields=['iteration', 'bom_iteration', 'kind'], name='manufacturing_fixed_bom_reference')]

class PlanDecision(models.Model):
    review = models.ForeignKey(PlanReview, on_delete=models.PROTECT, related_name='decisions')
    stage = models.CharField(max_length=10)
    approve = models.BooleanField()
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    comment = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['review', 'stage'], name='manufacturing_one_decision')]

class PlanRelease(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    review = models.OneToOneField(PlanReview, on_delete=models.PROTECT, related_name='release')
    manifest_blob = models.ForeignKey(Blob, on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

class Effectivity(models.Model):
    release = models.ForeignKey(PlanRelease, on_delete=models.PROTECT, related_name='windows')
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name='windows')
    position = models.PositiveIntegerField()
    selection = models.JSONField()
    configuration_key = models.CharField(max_length=64)
    first = models.PositiveBigIntegerField()
    last = models.PositiveBigIntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['release', 'position'], name='manufacturing_window_position'),
            models.CheckConstraint(condition=models.Q(first__gte=1, last__lte=999999999999, last__gte=models.F('first')), name='manufacturing_valid_range')]
        indexes = [models.Index(fields=['plan', 'configuration_key', 'first'], name='manufacturing_window_lookup')]

class BuildBaseline(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    window = models.ForeignKey(Effectivity, on_delete=models.PROTECT)
    configuration_key = models.CharField(max_length=64)
    unit_number = models.PositiveBigIntegerField()
    quantity = models.PositiveIntegerField()
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['plan', 'configuration_key', 'unit_number'], name='manufacturing_build_identity'),
            models.CheckConstraint(condition=models.Q(unit_number__gte=1, unit_number__lte=999999999999, quantity__gte=1, quantity__lte=1000000), name='manufacturing_build_bounds')]

class StopRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    release = models.ForeignKey(PlanRelease, on_delete=models.PROTECT, related_name='withdrawals')
    requester = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    approver = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    reason = models.CharField(max_length=1000)
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

class StopDecision(models.Model):
    request = models.OneToOneField(StopRequest, on_delete=models.PROTECT, related_name='decision')
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    approve = models.BooleanField()
    comment = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

class ReworkRequest(models.Model):
    """An additional, approved instruction; never edits the original build baseline."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    baseline = models.ForeignKey(BuildBaseline, on_delete=models.PROTECT, related_name='reworks')
    previous = models.ForeignKey('ReworkRelease', on_delete=models.PROTECT, null=True, related_name='+')
    target = models.ForeignKey(Effectivity, on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    key = models.CharField(max_length=100)
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    approver = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    manifest = models.JSONField()
    sha256 = models.CharField(max_length=64)
    reason = models.CharField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['actor','key'], name='manufacturing_rework_request_key')]

class ReworkDecision(models.Model):
    request = models.ForeignKey(ReworkRequest, on_delete=models.PROTECT, related_name='decisions')
    stage = models.CharField(max_length=10)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    approve = models.BooleanField()
    comment = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['request','stage'], name='manufacturing_rework_decision')]

class ReworkCancellation(models.Model):
    request = models.OneToOneField(ReworkRequest, on_delete=models.PROTECT, related_name='cancellation')
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

class ReworkRelease(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.OneToOneField(ReworkRequest, on_delete=models.PROTECT, related_name='release')
    baseline = models.ForeignKey(BuildBaseline, on_delete=models.PROTECT, related_name='rework_releases')
    number = models.PositiveIntegerField()
    manifest_blob = models.ForeignKey(Blob, on_delete=models.PROTECT)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['baseline','number'], name='manufacturing_rework_release_order')]

class WorkflowHandover(models.Model):
    review = models.ForeignKey(PlanReview, on_delete=models.PROTECT, null=True, related_name='handovers')
    rework = models.ForeignKey(ReworkRequest, on_delete=models.PROTECT, null=True, related_name='handovers')
    stop = models.ForeignKey(StopRequest, on_delete=models.PROTECT, null=True, related_name='handovers')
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
            models.UniqueConstraint(fields=['actor','key'], name='mfg_handover_actor_key'),
            models.UniqueConstraint(fields=['review','sequence'], name='mfg_handover_review_sequence'),
            models.UniqueConstraint(fields=['rework','sequence'], name='mfg_handover_rework_sequence'),
            models.UniqueConstraint(fields=['stop','sequence'], name='mfg_handover_stop_sequence'),
            models.CheckConstraint(condition=(models.Q(review__isnull=False,rework__isnull=True,stop__isnull=True)|models.Q(review__isnull=True,rework__isnull=False,stop__isnull=True)|models.Q(review__isnull=True,rework__isnull=True,stop__isnull=False)), name='mfg_handover_one_flow'),
            models.CheckConstraint(condition=models.Q(sequence__gte=1,sequence__lte=20), name='mfg_handover_sequence_limit'),
            models.CheckConstraint(condition=models.Q(stage__in=['REVIEW','APPROVAL']), name='mfg_handover_stage'),
            models.CheckConstraint(condition=~models.Q(from_user=models.F('to_user')), name='mfg_handover_different_user'),
        ]
