from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_issue_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source core_drawingissue%ROWTYPE; change core_drawingissueevent%ROWTYPE;
 author_id bigint; assigned_id bigint; source_time timestamptz;
BEGIN
 IF TG_OP='DELETE' THEN
  RAISE EXCEPTION 'issue notices cannot be deleted' USING ERRCODE='23514';
 END IF;
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
    OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
    OR NEW.read_at IS NULL THEN
   RAISE EXCEPTION 'only the first issue notice read receipt may be recorded' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 SELECT * INTO source FROM core_drawingissue WHERE id=NEW.issue_id;
 IF NEW.event_id IS NULL THEN
  author_id:=source.creator_id; assigned_id:=source.assignee_id; source_time:=source.created_at;
 ELSE
  SELECT * INTO change FROM core_drawingissueevent WHERE id=NEW.event_id;
  IF change.id IS NULL OR change.issue_id<>NEW.issue_id OR change.sequence<>NEW.sequence THEN
   RAISE EXCEPTION 'issue notice event mismatch' USING ERRCODE='23514';
  END IF;
  author_id:=change.actor_id; assigned_id:=change.assignee_id; source_time:=change.created_at;
 END IF;
 IF source.id IS NULL OR NEW.recipient_id=author_id
   OR NEW.recipient_id NOT IN (source.creator_id,assigned_id)
   OR NEW.created_at<source_time OR NEW.read_at IS NOT NULL THEN
  RAISE EXCEPTION 'issue notice recipient or source mismatch' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_notice_guard BEFORE INSERT OR UPDATE OR DELETE ON core_drawingissuenotice
 FOR EACH ROW EXECUTE FUNCTION rt_issue_notice_guard();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0026_drawing_issue_notices')]
    operations=[migrations.RunSQL(SQL)]
