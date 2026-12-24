from django.db import migrations

SQL=r'''
CREATE TRIGGER issue_evidence_immutable BEFORE UPDATE OR DELETE ON core_drawingissueevidence
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER issue_evidence_withdrawal_immutable BEFORE UPDATE OR DELETE ON core_drawingissueevidencewithdrawal
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_issue_evidence_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target core_drawingissueevent%ROWTYPE; source core_drawingissueevent%ROWTYPE;
 image_size bigint; image_count bigint; total_size bigint;
BEGIN
 SELECT * INTO target FROM core_drawingissueevent WHERE id=NEW.event_id;
 PERFORM 1 FROM core_drawingissue WHERE id=target.issue_id FOR UPDATE;
 IF target.id IS NULL OR target.action<>'COMMENT' THEN
  RAISE EXCEPTION 'issue image must bind an appended comment' USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='core_drawingissueevidence' THEN
  SELECT size INTO image_size FROM core_blob WHERE id=NEW.blob_id;
  SELECT count(*),COALESCE(sum(b.size),0) INTO image_count,total_size FROM core_drawingissueevidence e
    JOIN core_drawingissueevent v ON v.id=e.event_id JOIN core_blob b ON b.id=e.blob_id WHERE v.issue_id=target.issue_id;
  IF EXISTS(SELECT 1 FROM core_drawingissueevidencewithdrawal WHERE event_id=NEW.event_id)
    OR image_size IS NULL OR image_size<=0 OR image_size>10485760 OR image_count>=20 OR total_size+image_size>104857600
    OR length(btrim(NEW.name))=0 OR NEW.name ~ '[[:cntrl:]/\\]'
    OR NOT ((NEW.mime='image/png' AND NEW.name ~* '\.png$') OR (NEW.mime='image/jpeg' AND NEW.name ~* '\.jpe?g$')
      OR (NEW.mime='image/webp' AND NEW.name ~* '\.webp$')) THEN
   RAISE EXCEPTION 'invalid or excessive issue image evidence' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT v.* INTO source FROM core_drawingissueevidence e JOIN core_drawingissueevent v ON v.id=e.event_id WHERE e.id=NEW.evidence_id;
  IF source.id IS NULL OR source.issue_id<>target.issue_id OR source.sequence>=target.sequence
    OR EXISTS(SELECT 1 FROM core_drawingissueevidence WHERE event_id=NEW.event_id) THEN
   RAISE EXCEPTION 'issue image withdrawal source mismatch' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_evidence_insert BEFORE INSERT ON core_drawingissueevidence
 FOR EACH ROW EXECUTE FUNCTION rt_issue_evidence_insert();
CREATE TRIGGER issue_evidence_withdrawal_insert BEFORE INSERT ON core_drawingissueevidencewithdrawal
 FOR EACH ROW EXECUTE FUNCTION rt_issue_evidence_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0024_drawing_issue_evidence')]
    operations=[migrations.RunSQL(SQL)]
