from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_issue_resolution_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE reference_key uuid; reference_hash text; doc_key uuid;
BEGIN
 IF (NEW.resolution_release_id IS NULL AND NEW.resolution_sha256<>'')
   OR (NEW.resolution_release_id IS NOT NULL AND (NEW.action<>'RESOLVE' OR NEW.resolution_sha256 !~ '^[0-9a-f]{64}$')) THEN
  RAISE EXCEPTION 'resolution reference must bind a resolve event and snapshot digest' USING ERRCODE='23514'; END IF;
 reference_key=NEW.resolution_release_id;reference_hash=NEW.resolution_sha256;
 IF NEW.action='CLOSE' THEN
  SELECT resolution_release_id,resolution_sha256 INTO reference_key,reference_hash FROM core_drawingissueevent
   WHERE issue_id=NEW.issue_id AND action='RESOLVE' ORDER BY sequence DESC LIMIT 1;
 END IF;
 IF reference_key IS NOT NULL THEN
  SELECT v.document_id INTO doc_key FROM core_drawingissue i JOIN core_release r ON r.id=i.release_id
   JOIN core_revision v ON v.id=r.revision_id WHERE i.id=NEW.issue_id;
  PERFORM 1 FROM core_document WHERE id=doc_key FOR UPDATE;
  IF NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON v.id=r.revision_id
    JOIN core_snapshot s ON s.id=r.snapshot_id JOIN core_document d ON d.id=v.document_id
    WHERE r.id=reference_key AND d.id=doc_key AND d.current_release_id=r.id AND v.status='RELEASED'
      AND s.sha256=reference_hash AND r.created_at<=NEW.created_at) THEN
   RAISE EXCEPTION 'resolve or close requires the referenced current formal release' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_resolution_insert BEFORE INSERT ON core_drawingissueevent
 FOR EACH ROW EXECUTE FUNCTION rt_issue_resolution_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0028_issue_resolution_basis')]
    operations=[migrations.RunSQL(SQL)]
