from django.db import migrations

SQL=r'''
CREATE TRIGGER immutable_cad_property_adoption BEFORE UPDATE OR DELETE ON engineering_cadpropertyadoption
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_cad_property_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF jsonb_typeof(NEW.mappings) IS DISTINCT FROM 'array' OR jsonb_array_length(NEW.mappings)=0 THEN
  RAISE EXCEPTION 'CAD property adoption requires explicit mappings' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS(SELECT 1 FROM engineering_cadtask t JOIN engineering_cadverification v ON v.task_id=t.id
   JOIN core_attachment a ON a.id=t.attachment_id JOIN core_iteration src ON src.id=a.iteration_id
   JOIN core_iteration dst ON dst.id=NEW.iteration_id JOIN core_revision r ON r.id=dst.revision_id
   WHERE t.id=NEW.task_id AND t.operation='EXTRACT_PROPERTIES' AND t.status='SUCCESS'
   AND t.result->'test_only'='false'::jsonb AND dst.revision_id=src.revision_id AND dst.number=src.number+1
   AND dst.author_id=NEW.actor_id AND r.head_id=dst.id AND r.status='DRAFT'
   AND NOT EXISTS(SELECT 1 FROM engineering_cadverificationrecall q WHERE q.verification_id=v.id)
   AND NOT EXISTS(SELECT 1 FROM core_attachment x WHERE x.iteration_id=src.id AND NOT EXISTS(
    SELECT 1 FROM core_attachment y WHERE y.iteration_id=dst.id AND y.path=x.path AND y.blob_id=x.blob_id AND y.role=x.role AND y.pairing_note=x.pairing_note))
   AND (SELECT count(*) FROM core_attachment WHERE iteration_id=dst.id)=(SELECT count(*) FROM core_attachment WHERE iteration_id=src.id)
   AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(NEW.mappings) m WHERE
    (dst.metadata->'attributes'->(m->>'field')) IS DISTINCT FROM (m->'value')
    OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(dst.metadata->'cad_property_sources') p
     WHERE p->>'task_id'=t.id::text AND p->>'verification_id'=v.id::text AND p->>'field'=m->>'field'
      AND p->>'property_id'=m->>'property_id' AND p->'value'=m->'value'))
 ) THEN RAISE EXCEPTION 'CAD property adoption must preserve original attachments and bind verified mappings to the next draft'
  USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER cad_property_adoption_insert BEFORE INSERT ON engineering_cadpropertyadoption
 FOR EACH ROW EXECUTE FUNCTION rt_cad_property_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0009_cad_property_adoption')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
