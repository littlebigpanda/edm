from django.db import migrations

SQL=r'''
CREATE TRIGGER execution_task_immutable BEFORE UPDATE OR DELETE ON engineering_changeexecutiontask FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER execution_event_immutable BEFORE UPDATE OR DELETE ON engineering_changeexecutionevent FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_execution_task_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s engineering_engineeringsnapshot%ROWTYPE; released timestamptz;
BEGIN
 SELECT * INTO s FROM engineering_engineeringsnapshot WHERE id=NEW.snapshot_id FOR UPDATE;
 SELECT created_at INTO released FROM engineering_engineeringrelease WHERE snapshot_id=s.id;
 IF s.id IS NULL OR released IS NULL OR released>NEW.created_at OR s.sha256<>NEW.snapshot_sha256
  OR NEW.snapshot_sha256 !~ '^[0-9a-f]{64}$' OR NEW.request_sha256 !~ '^[0-9a-f]{64}$'
  OR NEW.created_by_id=NEW.assignee_id OR btrim(NEW.title)='' OR btrim(NEW.instructions)=''
  OR (SELECT count(*) FROM engineering_changeexecutiontask WHERE snapshot_id=s.id)>=25 THEN
  RAISE EXCEPTION 'invalid published change execution task' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER execution_task_insert BEFORE INSERT ON engineering_changeexecutiontask FOR EACH ROW EXECUTE FUNCTION rt_execution_task_insert();
CREATE FUNCTION rt_execution_event_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE t engineering_changeexecutiontask%ROWTYPE; previous engineering_changeexecutionevent%ROWTYPE;
 seq integer; status text; assigned integer; due date; expected text;
BEGIN
 SELECT * INTO t FROM engineering_changeexecutiontask WHERE id=NEW.task_id FOR UPDATE;
 SELECT * INTO previous FROM engineering_changeexecutionevent WHERE task_id=t.id ORDER BY sequence DESC LIMIT 1;
 seq=COALESCE(previous.sequence,0);status=COALESCE(previous.state,'OPEN');assigned=COALESCE(previous.assignee_id,t.assignee_id);
 due=CASE WHEN previous.id IS NULL THEN t.due_on ELSE previous.due_on END;
 expected=CASE NEW.action WHEN 'COMPLETE' THEN 'READY' WHEN 'ACCEPT' THEN 'ACCEPTED' WHEN 'REOPEN' THEN 'OPEN' WHEN 'CANCEL' THEN 'CANCELLED' ELSE status END;
 IF t.id IS NULL OR NEW.sequence<>seq+1 OR NEW.sequence>200 OR NEW.created_at<COALESCE(previous.created_at,t.created_at)
  OR NEW.request_sha256 !~ '^[0-9a-f]{64}$' OR btrim(NEW.text)='' OR status='CANCELLED' OR NEW.state<>expected
  OR (NEW.action='COMPLETE' AND (status<>'OPEN' OR NEW.actor_id<>assigned))
  OR (NEW.action='ACCEPT' AND (status<>'READY' OR NEW.actor_id=assigned))
  OR (NEW.action='REOPEN' AND (status NOT IN ('READY','ACCEPTED') OR NEW.actor_id=assigned))
  OR (NEW.action='CANCEL' AND status NOT IN ('OPEN','READY'))
  OR (NEW.action='ASSIGN' AND (status<>'OPEN' OR NEW.assignee_id=NEW.actor_id OR NEW.assignee_id=t.created_by_id))
  OR (NEW.action<>'ASSIGN' AND (NEW.assignee_id<>assigned OR NEW.due_on IS DISTINCT FROM due)) THEN
  RAISE EXCEPTION 'invalid execution state chain or independent confirmation' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER execution_event_insert BEFORE INSERT ON engineering_changeexecutionevent FOR EACH ROW EXECUTE FUNCTION rt_execution_event_insert();
'''
class Migration(migrations.Migration):
    dependencies=[('engineering','0015_change_execution_tasks')]
    operations=[migrations.RunSQL(SQL)]
