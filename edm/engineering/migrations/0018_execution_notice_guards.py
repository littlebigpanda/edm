from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_execution_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE t engineering_changeexecutiontask%ROWTYPE; e engineering_changeexecutionevent%ROWTYPE;
 latest_id bigint; author_id integer; assigned_id integer; source_time timestamptz; source_state text; source_due date;
BEGIN
 IF TG_OP='DELETE' THEN
  RAISE EXCEPTION 'execution notices cannot be deleted' USING ERRCODE='23514';
 END IF;
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
   OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
   OR NEW.read_at IS NULL OR NEW.read_at<NEW.created_at THEN
   RAISE EXCEPTION 'only the first execution notice read receipt may be recorded' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 SELECT * INTO t FROM engineering_changeexecutiontask WHERE id=NEW.task_id FOR UPDATE;
 IF NEW.event_id IS NULL THEN
  IF NEW.sequence<>0 THEN RAISE EXCEPTION 'execution notice origin sequence mismatch' USING ERRCODE='23514'; END IF;
  author_id:=t.created_by_id;assigned_id:=t.assignee_id;source_time:=t.created_at;source_state:='OPEN';source_due:=t.due_on;
 ELSE
  SELECT * INTO e FROM engineering_changeexecutionevent WHERE id=NEW.event_id;
  IF e.id IS NULL OR e.task_id<>NEW.task_id OR e.sequence<>NEW.sequence THEN
   RAISE EXCEPTION 'execution notice event mismatch' USING ERRCODE='23514'; END IF;
  author_id:=e.actor_id;assigned_id:=e.assignee_id;source_time:=e.created_at;source_state:=e.state;source_due:=e.due_on;
 END IF;
 IF t.id IS NULL OR NEW.state<>source_state OR NEW.due_on IS DISTINCT FROM source_due
  OR NEW.created_at<source_time OR NEW.read_at IS NOT NULL THEN
  RAISE EXCEPTION 'execution notice source mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.kind='UPDATE' THEN
  IF NEW.recipient_id=author_id OR NEW.recipient_id NOT IN (t.created_by_id,assigned_id) OR NEW.reminder_on IS NOT NULL THEN
   RAISE EXCEPTION 'execution update recipient mismatch' USING ERRCODE='23514'; END IF;
 ELSIF NEW.kind='DUE' THEN
  SELECT id INTO latest_id FROM engineering_changeexecutionevent WHERE task_id=t.id ORDER BY sequence DESC LIMIT 1;
  IF NEW.event_id IS DISTINCT FROM latest_id OR source_state NOT IN ('OPEN','READY') OR NEW.due_on IS NULL
   OR NEW.reminder_on IS NULL OR NEW.due_on>NEW.reminder_on
   OR NEW.reminder_on<>(NEW.created_at AT TIME ZONE 'Asia/Shanghai')::date
   OR NEW.recipient_id<>(CASE source_state WHEN 'OPEN' THEN assigned_id ELSE t.created_by_id END) THEN
   RAISE EXCEPTION 'execution due notice target mismatch' USING ERRCODE='23514'; END IF;
 ELSE RAISE EXCEPTION 'unknown execution notice kind' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER execution_notice_guard BEFORE INSERT OR UPDATE OR DELETE ON engineering_executionnotice
 FOR EACH ROW EXECUTE FUNCTION rt_execution_notice_guard();
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0017_execution_notices')]
    operations=[migrations.RunSQL(SQL)]
