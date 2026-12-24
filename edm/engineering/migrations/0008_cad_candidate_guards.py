from django.db import migrations

SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['engineering_cadverification','engineering_cadverificationrecall','engineering_cadadoption'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_cad_candidate BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_cad_candidate_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='engineering_cadverification' THEN
  IF NOT EXISTS(SELECT 1 FROM engineering_cadtask t JOIN core_blob b ON b.id=t.output_id
    WHERE t.id=NEW.task_id AND t.status='SUCCESS' AND t.source_hash=NEW.source_hash AND b.sha256=NEW.output_hash
    AND t.configuration=NEW.configuration AND t.requested_by_id<>NEW.actor_id AND t.result->'test_only'='false'::jsonb)
    OR NEW.checks->'opened_in_native_cad' IS DISTINCT FROM 'true'::jsonb
    OR NEW.checks->'configuration_checked' IS DISTINCT FROM 'true'::jsonb
    OR NEW.checks->'geometry_units_layout_checked' IS DISTINCT FROM 'true'::jsonb THEN
    RAISE EXCEPTION 'CAD verification must bind successful real output and independent checks' USING ERRCODE='23514'; END IF;
 ELSIF TG_TABLE_NAME='engineering_cadadoption' THEN
  IF NOT EXISTS(SELECT 1 FROM engineering_cadtask t JOIN engineering_cadverification v ON v.task_id=t.id
    JOIN core_attachment a ON a.id=t.attachment_id JOIN core_iteration src ON src.id=a.iteration_id
    JOIN core_iteration dst ON dst.id=NEW.iteration_id JOIN core_revision r ON r.id=dst.revision_id
    WHERE t.id=NEW.task_id AND dst.revision_id=src.revision_id AND dst.number=src.number+1
      AND dst.author_id=NEW.actor_id AND r.head_id=dst.id AND r.status='DRAFT'
      AND t.operation IN ('EXPORT_PDF','EXPORT_STEP')
      AND NOT EXISTS(SELECT 1 FROM engineering_cadverificationrecall q WHERE q.verification_id=v.id)
      AND EXISTS(SELECT 1 FROM core_attachment x WHERE x.iteration_id=dst.id AND x.blob_id=t.output_id AND x.path=NEW.path)
      AND NOT EXISTS(SELECT 1 FROM core_attachment x WHERE x.iteration_id=src.id AND NOT EXISTS(
        SELECT 1 FROM core_attachment y WHERE y.iteration_id=dst.id AND y.path=x.path AND y.blob_id=x.blob_id AND y.role=x.role AND y.pairing_note=x.pairing_note))
      AND (SELECT count(*) FROM core_attachment WHERE iteration_id=dst.id)=(SELECT count(*)+1 FROM core_attachment WHERE iteration_id=src.id)) THEN
    RAISE EXCEPTION 'CAD adoption must append to exact source iteration without replacing originals' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER cad_verification_insert BEFORE INSERT ON engineering_cadverification FOR EACH ROW EXECUTE FUNCTION rt_cad_candidate_insert();
CREATE TRIGGER cad_adoption_insert BEFORE INSERT ON engineering_cadadoption FOR EACH ROW EXECUTE FUNCTION rt_cad_candidate_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0007_cadtask_input_dependency_cadtask_input_manifest_and_more'),('core','0006_extension_identity_guards')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
