from django.db import migrations

SQL=r'''
-- Existing messages keep their identity, timestamps and read receipts. Derive the
-- assignment revision only from already-retained, earlier handover evidence.
UPDATE core_flowreminder r SET assignment_version=COALESCE((SELECT MAX(h.sequence) FROM core_flowhandover h
 WHERE (h.approval_id=r.approval_id OR h.change_id=r.change_id) AND h.created_at<=r.created_at),0);

CREATE OR REPLACE FUNCTION rt_flow_reminder_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source_digest text; current_stage text; creator bigint; reviewer bigint; approver bigint; previous integer;
 doc_key uuid; kind text; identity uuid; plan_key uuid; baseline_key uuid; info record; ctx jsonb;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
   OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
   OR (NEW.read_at IS NOT NULL AND NEW.read_at<NEW.created_at) THEN
   RAISE EXCEPTION 'reminder evidence is immutable' USING ERRCODE='23514'; END IF;
  RETURN NEW;
 END IF;
 IF NEW.approval_id IS NOT NULL THEN
  SELECT v.document_id INTO doc_key FROM core_approval a JOIN core_snapshot s ON s.id=a.snapshot_id
    JOIN core_iteration i ON i.id=s.iteration_id JOIN core_revision v ON v.id=i.revision_id WHERE a.id=NEW.approval_id;
  PERFORM 1 FROM core_document WHERE id=doc_key FOR UPDATE;
  PERFORM 1 FROM core_approval WHERE id=NEW.approval_id FOR UPDATE;
  SELECT s.sha256,a.status,(s.manifest->'workflow'->>'submitted_by')::bigint INTO source_digest,current_stage,creator
    FROM core_approval a JOIN core_snapshot s ON s.id=a.snapshot_id WHERE a.id=NEW.approval_id;
  IF EXISTS(SELECT 1 FROM engineering_changedocument WHERE approval_id=NEW.approval_id) OR
     EXISTS(SELECT 1 FROM core_release r JOIN core_approval a ON a.snapshot_id=r.snapshot_id WHERE a.id=NEW.approval_id) THEN
   RAISE EXCEPTION 'reminder must address the current whole flow' USING ERRCODE='23514'; END IF;
 ELSIF NEW.change_id IS NOT NULL THEN
  PERFORM 1 FROM engineering_changeset WHERE id=NEW.change_id FOR UPDATE;
  SELECT s.sha256,c.status,c.created_by_id INTO source_digest,current_stage,creator
   FROM engineering_changeset c JOIN engineering_engineeringsnapshot s ON s.change_id=c.id WHERE c.id=NEW.change_id;
 ELSIF NEW.document_void_id IS NOT NULL OR NEW.engineering_void_id IS NOT NULL THEN
  ctx=rt_void_context(NEW.document_void_id,NEW.engineering_void_id);
  source_digest=ctx->>'hash';creator=(ctx->>'sender')::bigint;
  current_stage=CASE WHEN ctx->>'status' IN ('PENDING','REQUESTED') THEN 'APPROVAL' ELSE ctx->>'status' END;
  approver=rt_void_actor(NEW.document_void_id,NEW.engineering_void_id,(ctx->>'original')::bigint);
  SELECT COALESCE(MAX(sequence),0) INTO previous FROM core_voidhandover WHERE document_request_id=NEW.document_void_id OR engineering_request_id=NEW.engineering_void_id;
 ELSE
  kind=CASE WHEN NEW.manufacturing_review_id IS NOT NULL THEN 'plan' WHEN NEW.rework_id IS NOT NULL THEN 'rework' ELSE 'stop' END;
  identity=COALESCE(NEW.manufacturing_review_id,NEW.rework_id,NEW.stop_id);
  SELECT plan_id INTO plan_key FROM rt_mfg_flow(kind,identity);
  PERFORM 1 FROM manufacturing_plan WHERE id=plan_key FOR UPDATE;
  IF kind='rework' THEN
   SELECT baseline_id INTO baseline_key FROM manufacturing_reworkrequest WHERE id=identity;
   PERFORM 1 FROM manufacturing_buildbaseline WHERE id=baseline_key FOR UPDATE;
   PERFORM 1 FROM manufacturing_reworkrequest WHERE id=identity FOR UPDATE;
  ELSIF kind='plan' THEN PERFORM 1 FROM manufacturing_planreview WHERE id=identity FOR UPDATE;
  ELSE PERFORM 1 FROM manufacturing_stoprequest WHERE id=identity FOR UPDATE; END IF;
  SELECT * INTO info FROM rt_mfg_flow(kind,identity);
  source_digest=info.source_hash;current_stage=info.current_stage;creator=info.creator;
  reviewer=rt_mfg_actor(kind,identity,'REVIEW');approver=rt_mfg_actor(kind,identity,'APPROVAL');
  SELECT COALESCE(MAX(sequence),0) INTO previous FROM manufacturing_workflowhandover WHERE review_id=NEW.manufacturing_review_id OR rework_id=NEW.rework_id OR stop_id=NEW.stop_id;
  IF NEW.stage='APPROVED' AND NOT rt_mfg_publisher(kind,identity,NEW.recipient_id) THEN
   RAISE EXCEPTION 'reminder publication recipient must be independent' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.approval_id IS NOT NULL OR NEW.change_id IS NOT NULL THEN
  reviewer=rt_flow_actor(NEW.approval_id,NEW.change_id,'REVIEW');approver=rt_flow_actor(NEW.approval_id,NEW.change_id,'APPROVAL');
  SELECT COALESCE(MAX(sequence),0) INTO previous FROM core_flowhandover WHERE approval_id=NEW.approval_id OR change_id=NEW.change_id;
 END IF;
 IF source_digest IS NULL OR NEW.source_hash IS DISTINCT FROM source_digest OR NEW.stage IS DISTINCT FROM current_stage
  OR NEW.sender_id IS DISTINCT FROM creator OR NEW.sender_id=NEW.recipient_id OR NEW.read_at IS NOT NULL
  OR length(btrim(NEW.comment))=0 OR length(btrim(NEW.key))=0 OR NEW.assignment_version IS DISTINCT FROM previous
  OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.sender_id AND is_active)
  OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.recipient_id AND is_active)
  OR (NEW.stage='REVIEW' AND NEW.recipient_id IS DISTINCT FROM reviewer)
  OR (NEW.stage='APPROVAL' AND NEW.recipient_id IS DISTINCT FROM approver) THEN
  RAISE EXCEPTION 'reminder source, assignment or recipient mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
'''

class Migration(migrations.Migration):
    dependencies=[('core','0020_unified_flow_reminders'),('manufacturing','0009_handover_guards')]
    operations=[migrations.RunSQL(SQL)]
