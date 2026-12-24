from django.db import migrations

SQL = r'''
CREATE FUNCTION rt_issue_due_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source core_drawingissue%ROWTYPE; change core_drawingissueevent%ROWTYPE;
 latest_id bigint; phase integer; source_time timestamptz; source_state text; source_due date; assigned_id integer;
BEGIN
 IF TG_OP='DELETE' THEN
  RAISE EXCEPTION 'issue due notices cannot be deleted' USING ERRCODE='23514';
 END IF;
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
    OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
    OR NEW.read_at IS NULL OR NEW.read_at<NEW.created_at THEN
   RAISE EXCEPTION 'only the first issue due notice read receipt may be recorded' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 SELECT * INTO source FROM core_drawingissue WHERE id=NEW.issue_id FOR UPDATE;
 IF source.id IS NULL THEN RAISE EXCEPTION 'issue due notice source missing' USING ERRCODE='23514'; END IF;
 IF NEW.event_id IS NULL THEN
  IF NEW.sequence<>0 THEN RAISE EXCEPTION 'issue due notice origin sequence mismatch' USING ERRCODE='23514'; END IF;
  source_time:=source.created_at; source_state:='OPEN'; source_due:=source.due_date; assigned_id:=source.assignee_id;
 ELSE
  SELECT * INTO change FROM core_drawingissueevent WHERE id=NEW.event_id;
  IF change.id IS NULL OR change.issue_id<>source.id OR change.sequence<>NEW.sequence THEN
   RAISE EXCEPTION 'issue due notice event mismatch' USING ERRCODE='23514'; END IF;
  source_time:=change.created_at; source_state:=change.state; source_due:=change.due_date; assigned_id:=change.assignee_id;
 END IF;
 SELECT id INTO latest_id FROM core_drawingissueevent WHERE issue_id=source.id ORDER BY sequence DESC LIMIT 1;
 SELECT COALESCE(MAX(sequence),0) INTO phase FROM core_drawingissueevent WHERE issue_id=source.id AND action<>'COMMENT';
 IF NEW.event_id IS DISTINCT FROM latest_id OR NEW.phase_sequence<>phase
   OR NEW.state<>source_state OR source_state NOT IN ('OPEN','IN_PROGRESS','RESOLVED')
   OR NEW.due_date IS DISTINCT FROM source_due OR NEW.due_date IS NULL
   OR NEW.assignee_id<>assigned_id OR NEW.created_at<source_time OR NEW.read_at IS NOT NULL
   OR NEW.due_date>NEW.reminder_on OR NEW.reminder_on<>(NEW.created_at AT TIME ZONE 'Asia/Shanghai')::date
   OR NEW.recipient_id<>(CASE source_state WHEN 'RESOLVED' THEN source.creator_id ELSE assigned_id END) THEN
  RAISE EXCEPTION 'issue due notice phase, date or recipient mismatch' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_due_notice_guard BEFORE INSERT OR UPDATE OR DELETE ON core_drawingissueduenotice
 FOR EACH ROW EXECUTE FUNCTION rt_issue_due_notice_guard();
'''


class Migration(migrations.Migration):
    dependencies = [('core', '0040_issue_due_notices')]
    operations = [migrations.RunSQL(SQL)]
