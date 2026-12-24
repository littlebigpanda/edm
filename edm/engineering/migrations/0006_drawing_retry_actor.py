from django.db import migrations
SQL=r'''
CREATE OR REPLACE FUNCTION rt_engineering_job_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE olddata jsonb; newdata jsonb; mutable text[];
BEGIN
 IF TG_TABLE_NAME='engineering_drawingjob' THEN
  mutable=ARRAY['status','token','lease_until','attempts','output_id','metadata','error','requested_by_id'];
  IF OLD.requested_by_id<>NEW.requested_by_id AND NOT (OLD.status='FAILED' AND NEW.status='PENDING') THEN RAISE EXCEPTION 'requester only changes on explicit failed-job retry' USING ERRCODE='23514'; END IF;
 ELSIF TG_TABLE_NAME='engineering_cadtask' THEN mutable=ARRAY['status','token','lease_until','attempts','output_id','result','error'];
 ELSE mutable=ARRAY['status','token','lease_until','attempts','external_id','error']; END IF;
 olddata=to_jsonb(OLD);newdata=to_jsonb(NEW);
 IF olddata-mutable IS DISTINCT FROM newdata-mutable OR (OLD.status='SUCCESS' AND olddata IS DISTINCT FROM newdata) THEN
 RAISE EXCEPTION 'job identity or successful output is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
'''
class Migration(migrations.Migration):
    dependencies=[('engineering','0005_collaboration_guards')]
    operations=[migrations.RunSQL(SQL)]
