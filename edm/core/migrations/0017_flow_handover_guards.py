from importlib import import_module
from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_flow_actor(approval_key bigint, change_key uuid, node text) RETURNS bigint LANGUAGE plpgsql STABLE AS $$
DECLARE base_actor bigint; selected_actor bigint;
BEGIN
 IF approval_key IS NOT NULL THEN
  SELECT change_id INTO change_key FROM engineering_changedocument WHERE approval_id=approval_key;
 END IF;
 IF change_key IS NOT NULL THEN
  SELECT CASE WHEN node='REVIEW' THEN reviewer_id ELSE approver_id END INTO base_actor FROM engineering_changeset WHERE id=change_key;
  SELECT to_user_id INTO selected_actor FROM core_flowhandover WHERE change_id=change_key AND stage=node ORDER BY sequence DESC LIMIT 1;
 ELSE
  SELECT CASE WHEN node='REVIEW' THEN reviewer_id ELSE approver_id END INTO base_actor FROM core_approval WHERE id=approval_key;
  SELECT to_user_id INTO selected_actor FROM core_flowhandover WHERE approval_id=approval_key AND stage=node ORDER BY sequence DESC LIMIT 1;
 END IF;
 RETURN COALESCE(selected_actor,base_actor);
END $$;

CREATE FUNCTION rt_flow_handover_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source_digest text; current_stage text; creator bigint; current_actor bigint; last_sequence integer; doc_key uuid; other_stage text; other_original bigint;
BEGIN
 IF NEW.approval_id IS NOT NULL THEN
  SELECT r.document_id INTO doc_key FROM core_approval a JOIN core_snapshot s ON s.id=a.snapshot_id
   JOIN core_iteration i ON i.id=s.iteration_id JOIN core_revision r ON r.id=i.revision_id WHERE a.id=NEW.approval_id;
  PERFORM 1 FROM core_document WHERE id=doc_key FOR UPDATE;
  PERFORM 1 FROM core_approval WHERE id=NEW.approval_id FOR UPDATE;
  SELECT s.sha256,a.status,(s.manifest->'workflow'->>'submitted_by')::bigint,
   CASE WHEN NEW.stage='REVIEW' THEN a.approver_id ELSE a.reviewer_id END
   INTO source_digest,current_stage,creator,other_original FROM core_approval a JOIN core_snapshot s ON s.id=a.snapshot_id WHERE a.id=NEW.approval_id;
  IF EXISTS(SELECT 1 FROM engineering_changedocument WHERE approval_id=NEW.approval_id) OR
   EXISTS(SELECT 1 FROM core_decision WHERE approval_id=NEW.approval_id AND stage=CASE WHEN NEW.stage='REVIEW' THEN 'review' ELSE 'approve' END) THEN
   RAISE EXCEPTION 'handover must address a whole undecided flow' USING ERRCODE='23514'; END IF;
  SELECT COALESCE(max(sequence),0) INTO last_sequence FROM core_flowhandover WHERE approval_id=NEW.approval_id;
 ELSE
  PERFORM 1 FROM engineering_changeset WHERE id=NEW.change_id FOR UPDATE;
  SELECT s.sha256,c.status,c.created_by_id,CASE WHEN NEW.stage='REVIEW' THEN c.approver_id ELSE c.reviewer_id END
   INTO source_digest,current_stage,creator,other_original FROM engineering_changeset c JOIN engineering_engineeringsnapshot s ON s.change_id=c.id WHERE c.id=NEW.change_id;
  IF EXISTS(SELECT 1 FROM engineering_engineeringdecision d JOIN engineering_engineeringsnapshot s ON d.snapshot_id=s.id
   WHERE s.change_id=NEW.change_id AND d.stage=CASE WHEN NEW.stage='REVIEW' THEN 'review' ELSE 'approve' END) THEN
   RAISE EXCEPTION 'completed decisions cannot be handed over' USING ERRCODE='23514'; END IF;
  SELECT COALESCE(max(sequence),0) INTO last_sequence FROM core_flowhandover WHERE change_id=NEW.change_id;
 END IF;
 current_actor:=rt_flow_actor(NEW.approval_id,NEW.change_id,NEW.stage);
 other_stage:=CASE WHEN NEW.stage='REVIEW' THEN 'APPROVAL' ELSE 'REVIEW' END;
 IF source_digest IS NULL OR source_digest<>NEW.source_hash OR current_stage<>NEW.stage OR current_actor<>NEW.from_user_id
  OR NEW.sequence<>last_sequence+1 OR NEW.actor_id NOT IN (creator,current_actor) OR length(trim(NEW.reason))=0
  OR NEW.to_user_id=other_original OR NEW.to_user_id=rt_flow_actor(NEW.approval_id,NEW.change_id,other_stage)
  OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.to_user_id AND is_active)
  OR (NEW.stage='APPROVAL' AND NEW.to_user_id=creator)
  OR EXISTS(SELECT 1 FROM core_flowhandover h WHERE (h.approval_id=NEW.approval_id OR h.change_id=NEW.change_id)
    AND h.stage=other_stage AND NEW.to_user_id IN (h.from_user_id,h.to_user_id)) THEN
  RAISE EXCEPTION 'handover source, sequence or participants mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER flow_handover_insert BEFORE INSERT ON core_flowhandover FOR EACH ROW EXECUTE FUNCTION rt_flow_handover_guard();
CREATE TRIGGER flow_handover_retain BEFORE UPDATE OR DELETE ON core_flowhandover FOR EACH ROW EXECUTE FUNCTION rt_append_only();
'''

# Retain all existing source/read-receipt guards; only resolve the current assignees differently.
REMINDER=import_module('edm.core.migrations.0011_flow_reminder_guards').SQL.split('CREATE TRIGGER')[0]
REMINDER=REMINDER.replace('CREATE FUNCTION','CREATE OR REPLACE FUNCTION',1).replace(
    ' IF source_hash IS NULL',
    " reviewer:=rt_flow_actor(NEW.approval_id,NEW.change_id,'REVIEW');\n approver:=rt_flow_actor(NEW.approval_id,NEW.change_id,'APPROVAL');\n IF source_hash IS NULL")

class Migration(migrations.Migration):
    dependencies=[('core','0016_flow_handover')]
    operations=[migrations.RunSQL(SQL+REMINDER,migrations.RunSQL.noop)]
