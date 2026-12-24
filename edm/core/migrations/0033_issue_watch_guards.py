from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_issue_watch_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE seq integer; source_time timestamptz; notice_time timestamptz;
BEGIN
 IF TG_OP='DELETE' THEN
  RAISE EXCEPTION 'issue subscription evidence cannot be deleted' USING ERRCODE='23514';
 END IF;
 IF TG_OP='UPDATE' THEN
  SELECT max(created_at) INTO notice_time FROM core_drawingissuenotice WHERE watch_id=OLD.id;
  IF (to_jsonb(NEW)-'stopped_at') IS DISTINCT FROM (to_jsonb(OLD)-'stopped_at')
    OR OLD.stopped_at IS NOT NULL OR NEW.stopped_at IS NULL
    OR NEW.stopped_at<OLD.created_at OR NEW.stopped_at<notice_time THEN
   RAISE EXCEPTION 'only the first subscription stop may be recorded' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 SELECT coalesce(max(sequence),0),max(created_at) INTO seq,source_time FROM core_drawingissueevent WHERE issue_id=NEW.issue_id;
 IF source_time IS NULL THEN SELECT created_at INTO source_time FROM core_drawingissue WHERE id=NEW.issue_id; END IF;
 IF source_time IS NULL OR NEW.after_sequence<>seq OR NEW.created_at<source_time OR NEW.stopped_at IS NOT NULL THEN
  RAISE EXCEPTION 'subscription must start at the current issue sequence' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_watch_guard BEFORE INSERT OR UPDATE OR DELETE ON core_drawingissuewatch
 FOR EACH ROW EXECUTE FUNCTION rt_issue_watch_guard();

CREATE OR REPLACE FUNCTION rt_issue_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source core_drawingissue%ROWTYPE; change core_drawingissueevent%ROWTYPE;
 subscription core_drawingissuewatch%ROWTYPE;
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
 IF source.id IS NULL OR NEW.recipient_id=author_id OR NEW.created_at<source_time OR NEW.read_at IS NOT NULL THEN
  RAISE EXCEPTION 'issue notice source mismatch' USING ERRCODE='23514';
 END IF;
 IF NEW.recipient_id IN (source.creator_id,assigned_id) THEN
  IF NEW.watch_id IS NOT NULL THEN RAISE EXCEPTION 'participant notice does not require a subscription' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT * INTO subscription FROM core_drawingissuewatch WHERE id=NEW.watch_id;
  IF subscription.id IS NULL OR subscription.issue_id<>NEW.issue_id OR subscription.user_id<>NEW.recipient_id
    OR subscription.stopped_at IS NOT NULL OR NEW.sequence<=subscription.after_sequence
    OR NEW.event_id IS NULL OR source_time<subscription.created_at THEN
   RAISE EXCEPTION 'issue watcher notice has no matching active subscription' USING ERRCODE='23514';
  END IF;
 END IF;
 RETURN NEW;
END $$;
'''

class Migration(migrations.Migration):
    dependencies=[('core','0032_issue_watches')]
    operations=[migrations.RunSQL(SQL)]
