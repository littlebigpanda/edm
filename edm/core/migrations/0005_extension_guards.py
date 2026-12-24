from django.db import migrations

SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['core_configurationrevision','core_numberallocation','core_migrationjob','core_uploadchunk'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_extension BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_configuration_head() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.kind<>NEW.kind OR OLD.key<>NEW.key THEN RAISE EXCEPTION 'configuration identity fixed' USING ERRCODE='23514'; END IF;
 IF NEW.head_id IS DISTINCT FROM OLD.head_id THEN
  IF NEW.version<>OLD.version+1 OR NOT EXISTS(SELECT 1 FROM core_configurationrevision r WHERE r.id=NEW.head_id AND r.kind=NEW.kind AND r.key=NEW.key AND r.number=NEW.version) THEN
   RAISE EXCEPTION 'configuration head/version mismatch' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER configuration_head BEFORE UPDATE ON core_configuration FOR EACH ROW EXECUTE FUNCTION rt_configuration_head();
CREATE FUNCTION rt_upload_session_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (OLD.actor_id,OLD.document_id,OLD.key,OLD.source_head_id,OLD.manifest,OLD.migration_row_id,OLD.created_at)
  IS DISTINCT FROM (NEW.actor_id,NEW.document_id,NEW.key,NEW.source_head_id,NEW.manifest,NEW.migration_row_id,NEW.created_at) THEN
  RAISE EXCEPTION 'upload identity fixed' USING ERRCODE='23514'; END IF;
 IF OLD.status<>'OPEN' AND NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'completed upload fixed' USING ERRCODE='23514'; END IF;
 IF NEW.status NOT IN ('OPEN','COMMITTED','ABORTED') THEN RAISE EXCEPTION 'upload status invalid' USING ERRCODE='23514'; END IF;
 IF (NEW.status='COMMITTED') IS DISTINCT FROM (NEW.receipt_id IS NOT NULL) THEN RAISE EXCEPTION 'upload receipt/status mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.receipt_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core_iteration i JOIN core_revision r ON r.id=i.revision_id WHERE i.id=NEW.receipt_id AND r.document_id=NEW.document_id AND i.author_id=NEW.actor_id) THEN
  RAISE EXCEPTION 'upload receipt must bind same document and actor' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER upload_session_guard BEFORE UPDATE ON core_uploadsession FOR EACH ROW EXECUTE FUNCTION rt_upload_session_guard();
CREATE FUNCTION rt_upload_chunk_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE manifest jsonb; expected bigint;
BEGIN
 SELECT s.manifest INTO manifest FROM core_uploadsession s WHERE s.id=NEW.session_id AND s.status='OPEN' FOR UPDATE;
 IF manifest IS NULL OR NEW.file_index>=jsonb_array_length(manifest) OR NEW.offset%8388608<>0 THEN RAISE EXCEPTION 'upload chunk target invalid' USING ERRCODE='23514'; END IF;
 expected=LEAST(8388608,(manifest->NEW.file_index->>'size')::bigint-NEW.offset);
 IF NEW.size<>expected OR expected<=0 OR NEW.sha256!~'^[a-f0-9]{64}$' THEN RAISE EXCEPTION 'upload chunk size/hash invalid' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER upload_chunk_guard BEFORE INSERT ON core_uploadchunk FOR EACH ROW EXECUTE FUNCTION rt_upload_chunk_guard();
CREATE FUNCTION rt_migration_row_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (OLD.job_id,OLD.position,OLD.source) IS DISTINCT FROM (NEW.job_id,NEW.position,NEW.source) OR
  (OLD.document_id IS NOT NULL AND OLD.document_id IS DISTINCT FROM NEW.document_id) OR
  (OLD.iteration_id IS NOT NULL AND OLD.iteration_id IS DISTINCT FROM NEW.iteration_id) THEN RAISE EXCEPTION 'migration identity/receipt fixed' USING ERRCODE='23514'; END IF;
 IF NOT ((OLD.status=NEW.status) OR (OLD.status='PLANNED' AND NEW.status IN ('CREATED','RETRACTED')) OR (OLD.status='CREATED' AND NEW.status IN ('UPLOADED','RETRACTED')) OR (OLD.status='UPLOADED' AND NEW.status='RETRACTED')) THEN
  RAISE EXCEPTION 'migration transition invalid' USING ERRCODE='23514'; END IF;
 IF NEW.iteration_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core_iteration i JOIN core_revision r ON r.id=i.revision_id WHERE i.id=NEW.iteration_id AND r.document_id=NEW.document_id) THEN
  RAISE EXCEPTION 'migration receipt mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER migration_row_guard BEFORE UPDATE ON core_migrationrow FOR EACH ROW EXECUTE FUNCTION rt_migration_row_guard();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0004_configurationrevision_configuration_migrationjob_and_more')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
