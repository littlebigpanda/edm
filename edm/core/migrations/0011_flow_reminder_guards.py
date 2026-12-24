from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_flow_reminder_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source_hash text; current_stage text; creator bigint; reviewer bigint; approver bigint;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (NEW.sender_id,NEW.recipient_id,NEW.approval_id,NEW.change_id,NEW.key,NEW.source_hash,NEW.stage,NEW.comment,NEW.created_at)
   IS DISTINCT FROM (OLD.sender_id,OLD.recipient_id,OLD.approval_id,OLD.change_id,OLD.key,OLD.source_hash,OLD.stage,OLD.comment,OLD.created_at)
   OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
   OR (NEW.read_at IS NOT NULL AND NEW.read_at<NEW.created_at) THEN
   RAISE EXCEPTION 'reminder evidence is immutable' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 IF NEW.approval_id IS NOT NULL THEN
  SELECT s.sha256,a.status,(s.manifest->'workflow'->>'submitted_by')::bigint,a.reviewer_id,a.approver_id
   INTO source_hash,current_stage,creator,reviewer,approver FROM core_approval a JOIN core_snapshot s ON a.snapshot_id=s.id WHERE a.id=NEW.approval_id;
  IF EXISTS(SELECT 1 FROM engineering_changedocument WHERE approval_id=NEW.approval_id) OR
   EXISTS(SELECT 1 FROM core_release r JOIN core_approval a ON r.snapshot_id=a.snapshot_id WHERE a.id=NEW.approval_id) THEN
   RAISE EXCEPTION 'reminder must address the current whole flow' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT s.sha256,c.status,c.created_by_id,c.reviewer_id,c.approver_id INTO source_hash,current_stage,creator,reviewer,approver
   FROM engineering_changeset c JOIN engineering_engineeringsnapshot s ON s.change_id=c.id WHERE c.id=NEW.change_id;
 END IF;
 IF source_hash IS NULL OR NEW.source_hash<>source_hash OR NEW.stage<>current_stage OR NEW.sender_id<>creator
  OR NEW.sender_id=NEW.recipient_id OR NEW.read_at IS NOT NULL OR length(trim(NEW.comment))=0
  OR (NEW.stage='REVIEW' AND NEW.recipient_id<>reviewer) OR (NEW.stage='APPROVAL' AND NEW.recipient_id<>approver) THEN
  RAISE EXCEPTION 'reminder source or recipient mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER flow_reminder_guard BEFORE INSERT OR UPDATE ON core_flowreminder FOR EACH ROW EXECUTE FUNCTION rt_flow_reminder_guard();
CREATE TRIGGER flow_reminder_retain BEFORE DELETE ON core_flowreminder FOR EACH ROW EXECUTE FUNCTION rt_append_only();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0010_flow_reminder')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
