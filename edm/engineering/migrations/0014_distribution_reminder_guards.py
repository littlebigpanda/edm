from django.db import migrations

SQL=r'''
CREATE TRIGGER distribution_reminder_immutable BEFORE UPDATE OR DELETE ON engineering_distributionreminder
FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_distribution_reminder_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d engineering_distribution%ROWTYPE; a core_auditevent%ROWTYPE; v integer; due date;
BEGIN
 SELECT * INTO d FROM engineering_distribution WHERE id=NEW.distribution_id FOR UPDATE;
 SELECT * INTO a FROM core_auditevent WHERE id=NEW.audit_id;
 SELECT COALESCE(MAX(number),0) INTO v FROM engineering_distributiondeadline WHERE distribution_id=d.id;
 SELECT due_on INTO due FROM engineering_distributiondeadline WHERE distribution_id=d.id AND stage=NEW.stage ORDER BY number DESC LIMIT 1;
 IF NEW.deadline_version<>v OR NEW.due_on IS DISTINCT FROM due OR length(trim(NEW.comment))=0 OR NEW.request_sha256 !~ '^[0-9a-f]{64}$'
 OR a.action<>'distribution.remind' OR a.actor_id IS DISTINCT FROM NEW.actor_id OR a.object_id<>d.id::text
 OR a.detail->>'stage' IS DISTINCT FROM NEW.stage OR a.detail->>'comment' IS DISTINCT FROM NEW.comment
 OR a.detail->'deadline_version' IS DISTINCT FROM to_jsonb(NEW.deadline_version)
 OR a.detail->'due_on' IS DISTINCT FROM COALESCE(to_jsonb(NEW.due_on::text),'null'::jsonb)
 OR jsonb_typeof(a.detail->'recipients') IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'Invalid distribution reminder source' USING ERRCODE='23514'; END IF;
 IF (NEW.stage='RECEIVED' AND (d.status<>'ACTIVE' OR (d.expires IS NOT NULL AND d.expires<=clock_timestamp())))
 OR (NEW.stage='RETURNED' AND d.status<>'RECALLED') THEN
  RAISE EXCEPTION 'Invalid distribution reminder stage' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM engineering_distributionreminder WHERE distribution_id=d.id AND stage=NEW.stage AND created_at>clock_timestamp()-interval '10 minutes') THEN
  RAISE EXCEPTION 'Distribution reminder cooldown' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER distribution_reminder_insert BEFORE INSERT ON engineering_distributionreminder
FOR EACH ROW EXECUTE FUNCTION rt_distribution_reminder_insert();

CREATE FUNCTION rt_distribution_reminder_delivery() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b engineering_distributionreminder%ROWTYPE; recipients jsonb;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Reminder delivery is retained' USING ERRCODE='23514'; END IF;
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
   OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at) THEN
   RAISE EXCEPTION 'Only first read timestamp may change' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT * INTO b FROM engineering_distributionreminder WHERE id=NEW.reminder_id;
  PERFORM 1 FROM engineering_distribution WHERE id=b.distribution_id FOR UPDATE;
  SELECT detail->'recipients' INTO recipients FROM core_auditevent WHERE id=b.audit_id;
  IF NEW.read_at IS NOT NULL OR NOT (recipients @> jsonb_build_array(NEW.recipient_id))
   OR NOT EXISTS(SELECT 1 FROM engineering_distributionrecipient p JOIN auth_user u ON u.id=p.user_id WHERE p.distribution_id=b.distribution_id AND p.user_id=NEW.recipient_id AND u.is_active)
   OR EXISTS(SELECT 1 FROM engineering_receipt WHERE distribution_id=b.distribution_id AND actor_id=NEW.recipient_id AND stage=b.stage) THEN
   RAISE EXCEPTION 'Invalid fixed reminder recipient' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.read_at IS NOT NULL AND NEW.read_at<(SELECT created_at FROM engineering_distributionreminder WHERE id=NEW.reminder_id) THEN
  RAISE EXCEPTION 'Invalid read time' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER distribution_reminder_delivery BEFORE INSERT OR UPDATE OR DELETE ON engineering_distributionreminderdelivery
FOR EACH ROW EXECUTE FUNCTION rt_distribution_reminder_delivery();

CREATE FUNCTION rt_distribution_reminder_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE intended jsonb; actual jsonb;
BEGIN
 SELECT detail->'recipients' INTO intended FROM core_auditevent WHERE id=NEW.audit_id;
 SELECT COALESCE(jsonb_agg(recipient_id ORDER BY recipient_id),'[]'::jsonb) INTO actual FROM engineering_distributionreminderdelivery WHERE reminder_id=NEW.id;
 IF actual='[]'::jsonb OR intended IS DISTINCT FROM actual THEN
  RAISE EXCEPTION 'Incomplete reminder recipients' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER distribution_reminder_complete AFTER INSERT ON engineering_distributionreminder
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION rt_distribution_reminder_complete();
'''

REVERSE='''
DROP TRIGGER distribution_reminder_complete ON engineering_distributionreminder;
DROP FUNCTION rt_distribution_reminder_complete();
DROP TRIGGER distribution_reminder_delivery ON engineering_distributionreminderdelivery;
DROP FUNCTION rt_distribution_reminder_delivery();
DROP TRIGGER distribution_reminder_insert ON engineering_distributionreminder;
DROP FUNCTION rt_distribution_reminder_insert();
DROP TRIGGER distribution_reminder_immutable ON engineering_distributionreminder;
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0013_distribution_reminders')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
