from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_issue_placement_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE point jsonb; file_key uuid;
BEGIN
 point=NEW.placement;
 IF point='{}'::jsonb THEN RETURN NEW; END IF;
 IF jsonb_typeof(point) IS DISTINCT FROM 'object' THEN
   RAISE EXCEPTION 'invalid issue placement shape' USING ERRCODE='23514'; END IF;
 IF (SELECT count(*) FROM jsonb_object_keys(point))<>5 OR NOT point ?& ARRAY['attachment_id','sha256','page','x','y']
   OR jsonb_typeof(point->'attachment_id') IS DISTINCT FROM 'string'
   OR (point->>'attachment_id') !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
   OR jsonb_typeof(point->'sha256') IS DISTINCT FROM 'string' OR (point->>'sha256') !~ '^[0-9a-f]{64}$'
   OR jsonb_typeof(point->'page') IS DISTINCT FROM 'number' OR (point->>'page') !~ '^[0-9]+$'
   OR jsonb_typeof(point->'x') IS DISTINCT FROM 'number' OR jsonb_typeof(point->'y') IS DISTINCT FROM 'number' THEN
   RAISE EXCEPTION 'invalid issue placement fields' USING ERRCODE='23514'; END IF;
 IF (point->>'page')::numeric NOT BETWEEN 1 AND 2000 OR (point->>'x')::numeric NOT BETWEEN 0 AND 1 OR (point->>'y')::numeric NOT BETWEEN 0 AND 1 THEN
   RAISE EXCEPTION 'invalid issue placement coordinates' USING ERRCODE='23514'; END IF;
 file_key=(point->>'attachment_id')::uuid;
 IF NOT EXISTS(SELECT 1 FROM core_attachment a JOIN core_blob b ON b.id=a.blob_id
   JOIN core_snapshot s ON s.iteration_id=a.iteration_id JOIN core_release r ON r.snapshot_id=s.id
   WHERE a.id=file_key AND r.id=NEW.release_id AND lower(a.name) LIKE '%.pdf' AND b.sha256=point->>'sha256') THEN
   RAISE EXCEPTION 'issue placement must bind a PDF in the feedback release' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_placement_insert BEFORE INSERT ON core_drawingissue FOR EACH ROW EXECUTE FUNCTION rt_issue_placement_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0030_issue_placement')]
    operations=[migrations.RunSQL(SQL,reverse_sql='DROP TRIGGER issue_placement_insert ON core_drawingissue; DROP FUNCTION rt_issue_placement_insert();')]
