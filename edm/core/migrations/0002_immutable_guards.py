from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'immutable engineering record: %', TG_TABLE_NAME USING ERRCODE='23514'; END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['core_blob','core_iteration','core_attachment','core_snapshot','core_decision','core_release','core_auditevent'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_attachment_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM core_snapshot WHERE iteration_id=NEW.iteration_id) THEN
  RAISE EXCEPTION 'snapshot attachment collection is frozen' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER frozen_collection BEFORE INSERT ON core_attachment FOR EACH ROW EXECUTE FUNCTION rt_attachment_frozen();
CREATE FUNCTION rt_preview_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM core_snapshot s JOIN core_attachment a ON s.iteration_id=a.iteration_id WHERE a.id=OLD.attachment_id) THEN
  RAISE EXCEPTION 'snapshot preview is frozen' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER frozen_preview BEFORE UPDATE OR DELETE ON core_previewjob FOR EACH ROW EXECUTE FUNCTION rt_preview_frozen();
CREATE FUNCTION rt_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.document_id<>NEW.document_id OR OLD.number<>NEW.number OR OLD.label<>NEW.label THEN
  RAISE EXCEPTION 'revision identity is immutable' USING ERRCODE='23514';
 END IF;
 IF OLD.status<>'DRAFT' AND OLD.head_id IS DISTINCT FROM NEW.head_id THEN
  RAISE EXCEPTION 'frozen revision head' USING ERRCODE='23514';
 END IF;
 IF OLD.status IN ('RELEASED','SUPERSEDED','VOID') AND NEW.status NOT IN ('RELEASED','SUPERSEDED','VOID') THEN
  RAISE EXCEPTION 'formal revision cannot become draft' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER revision_guard BEFORE UPDATE ON core_revision FOR EACH ROW EXECUTE FUNCTION rt_revision_guard();
CREATE FUNCTION rt_approval_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.snapshot_id<>NEW.snapshot_id OR OLD.reviewer_id<>NEW.reviewer_id OR OLD.approver_id<>NEW.approver_id OR OLD.template_version<>NEW.template_version THEN
  RAISE EXCEPTION 'approval identity is immutable' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER approval_guard BEFORE UPDATE ON core_approval FOR EACH ROW EXECUTE FUNCTION rt_approval_guard();
CREATE FUNCTION rt_document_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.code<>NEW.code OR OLD.namespace<>NEW.namespace THEN
  RAISE EXCEPTION 'document code is permanent' USING ERRCODE='23514';
 END IF;
 IF NEW.current_release_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON r.revision_id=v.id WHERE r.id=NEW.current_release_id AND v.document_id=NEW.id) THEN
  RAISE EXCEPTION 'release belongs to another document' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER document_guard BEFORE UPDATE ON core_document FOR EACH ROW EXECUTE FUNCTION rt_document_guard();
ALTER TABLE core_grant ADD CONSTRAINT grant_one_target CHECK ((scope_id IS NULL) <> (document_id IS NULL));
'''

REVERSE='''
ALTER TABLE core_grant DROP CONSTRAINT grant_one_target;
DROP TRIGGER document_guard ON core_document; DROP FUNCTION rt_document_guard();
DROP TRIGGER approval_guard ON core_approval; DROP FUNCTION rt_approval_guard();
DROP TRIGGER revision_guard ON core_revision; DROP FUNCTION rt_revision_guard();
DROP TRIGGER frozen_preview ON core_previewjob; DROP FUNCTION rt_preview_frozen();
DROP TRIGGER frozen_collection ON core_attachment; DROP FUNCTION rt_attachment_frozen();
DO $$ DECLARE t text; BEGIN FOREACH t IN ARRAY ARRAY['core_blob','core_iteration','core_attachment','core_snapshot','core_decision','core_release','core_auditevent'] LOOP
 EXECUTE format('DROP TRIGGER immutable_record ON %I',t); END LOOP; END $$;
DROP FUNCTION rt_append_only();
'''
class Migration(migrations.Migration):
    dependencies=[('core','0001_initial')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
