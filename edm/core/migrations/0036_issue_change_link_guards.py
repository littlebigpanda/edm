from django.db import migrations

SQL=r'''
CREATE TRIGGER issue_change_link_immutable BEFORE UPDATE OR DELETE ON core_drawingissuechangelink
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER issue_change_withdrawal_immutable BEFORE UPDATE OR DELETE ON core_drawingissuechangewithdrawal
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_issue_change_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target core_drawingissueevent%ROWTYPE; origin core_drawingissueevent%ROWTYPE;
 frozen engineering_engineeringsnapshot%ROWTYPE; source_doc uuid;
BEGIN
 SELECT * INTO target FROM core_drawingissueevent WHERE id=NEW.event_id;
 PERFORM 1 FROM core_drawingissue WHERE id=target.issue_id FOR UPDATE;
 IF target.id IS NULL OR target.action<>'COMMENT' OR target.resolution_release_id IS NOT NULL
  OR EXISTS(SELECT 1 FROM core_drawingissueevidence WHERE event_id=NEW.event_id)
  OR EXISTS(SELECT 1 FROM core_drawingissueevidencewithdrawal WHERE event_id=NEW.event_id) THEN
  RAISE EXCEPTION 'change association must bind a distinct issue comment' USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='core_drawingissuechangelink' THEN
  SELECT * INTO frozen FROM engineering_engineeringsnapshot WHERE id=NEW.snapshot_id;
  SELECT r.document_id INTO source_doc FROM core_drawingissue i JOIN core_release p ON p.id=i.release_id
   JOIN core_revision r ON r.id=p.revision_id WHERE i.id=target.issue_id;
  IF NEW.issue_id<>target.issue_id OR frozen.id IS NULL OR frozen.sha256<>NEW.snapshot_sha256
   OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$' OR frozen.created_at>target.created_at
   OR (SELECT count(*) FROM core_drawingissuechangelink WHERE issue_id=NEW.issue_id)>=20
   OR EXISTS(SELECT 1 FROM core_drawingissuechangewithdrawal WHERE event_id=NEW.event_id)
   OR EXISTS(SELECT 1 FROM core_drawingissuechangelink l WHERE l.issue_id=NEW.issue_id AND l.snapshot_id=NEW.snapshot_id
       AND NOT EXISTS(SELECT 1 FROM core_drawingissuechangewithdrawal w WHERE w.link_id=l.id))
   OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(COALESCE(frozen.manifest->'documents','[]'::jsonb)) x
       JOIN core_snapshot s ON s.id::text=x->>'snapshot_id' AND s.sha256=x->>'sha256'
       JOIN core_iteration t ON t.id=s.iteration_id JOIN core_revision r ON r.id=t.revision_id
       WHERE r.document_id=source_doc) THEN
   RAISE EXCEPTION 'issue change must bind one exact relevant frozen snapshot' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT e.* INTO origin FROM core_drawingissuechangelink l JOIN core_drawingissueevent e ON e.id=l.event_id WHERE l.id=NEW.link_id;
  IF origin.id IS NULL OR origin.issue_id<>target.issue_id OR origin.sequence>=target.sequence
   OR EXISTS(SELECT 1 FROM core_drawingissuechangelink WHERE event_id=NEW.event_id) THEN
   RAISE EXCEPTION 'issue change withdrawal source mismatch' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_change_link_insert BEFORE INSERT ON core_drawingissuechangelink
 FOR EACH ROW EXECUTE FUNCTION rt_issue_change_insert();
CREATE TRIGGER issue_change_withdrawal_insert BEFORE INSERT ON core_drawingissuechangewithdrawal
 FOR EACH ROW EXECUTE FUNCTION rt_issue_change_insert();

CREATE FUNCTION rt_issue_comment_kind_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM core_drawingissuechangelink WHERE event_id=NEW.event_id)
  OR EXISTS(SELECT 1 FROM core_drawingissuechangewithdrawal WHERE event_id=NEW.event_id) THEN
  RAISE EXCEPTION 'an issue change comment cannot also carry image evidence' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_evidence_change_kind BEFORE INSERT ON core_drawingissueevidence
 FOR EACH ROW EXECUTE FUNCTION rt_issue_comment_kind_guard();
CREATE TRIGGER issue_evidence_withdrawal_change_kind BEFORE INSERT ON core_drawingissueevidencewithdrawal
 FOR EACH ROW EXECUTE FUNCTION rt_issue_comment_kind_guard();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0035_issue_change_links')]
    operations=[migrations.RunSQL(SQL)]
