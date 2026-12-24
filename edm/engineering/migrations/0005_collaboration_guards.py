from django.db import migrations
SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['distributionrecipient','receipt','controlledcopy','voiddecision'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON engineering_%s FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_distribution_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-'status') IS DISTINCT FROM (to_jsonb(NEW)-'status') THEN RAISE EXCEPTION 'distribution identity is immutable' USING ERRCODE='23514'; END IF;
 IF OLD.status='RECALLED' AND NEW.status<>'RECALLED' THEN RAISE EXCEPTION 'recalled distribution cannot be reactivated' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER distribution_guard BEFORE UPDATE ON engineering_distribution FOR EACH ROW EXECUTE FUNCTION rt_distribution_guard();
CREATE FUNCTION rt_recipient_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM core_auditevent WHERE action='distribution.create' AND object_id=NEW.distribution_id::text) THEN RAISE EXCEPTION 'recipient collection already issued' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER recipient_guard BEFORE INSERT ON engineering_distributionrecipient FOR EACH ROW EXECUTE FUNCTION rt_recipient_guard();
CREATE FUNCTION rt_engineering_void_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-'status') IS DISTINCT FROM (to_jsonb(NEW)-'status') OR (OLD.status<>'REQUESTED' AND NEW.status<>OLD.status) THEN RAISE EXCEPTION 'void request evidence is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER void_guard BEFORE UPDATE ON engineering_engineeringvoid FOR EACH ROW EXECUTE FUNCTION rt_engineering_void_guard();
CREATE FUNCTION rt_engineering_job_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE olddata jsonb; newdata jsonb; mutable text[];
BEGIN
 IF TG_TABLE_NAME='engineering_drawingjob' THEN mutable=ARRAY['status','token','lease_until','attempts','output_id','metadata','error'];
 ELSIF TG_TABLE_NAME='engineering_cadtask' THEN mutable=ARRAY['status','token','lease_until','attempts','output_id','result','error'];
 ELSE mutable=ARRAY['status','token','lease_until','attempts','external_id','error']; END IF;
 olddata=to_jsonb(OLD);newdata=to_jsonb(NEW);
 IF olddata-mutable IS DISTINCT FROM newdata-mutable OR (OLD.status='SUCCESS' AND olddata IS DISTINCT FROM newdata) THEN
 RAISE EXCEPTION 'job identity or successful output is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER drawing_guard BEFORE UPDATE ON engineering_drawingjob FOR EACH ROW EXECUTE FUNCTION rt_engineering_job_guard();
CREATE TRIGGER cad_task_guard BEFORE UPDATE ON engineering_cadtask FOR EACH ROW EXECUTE FUNCTION rt_engineering_job_guard();
CREATE TRIGGER erp_guard BEFORE UPDATE ON engineering_erpdelivery FOR EACH ROW EXECUTE FUNCTION rt_engineering_job_guard();
CREATE FUNCTION rt_cad_node_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-'active') IS DISTINCT FROM (to_jsonb(NEW)-'active') THEN RAISE EXCEPTION 'node identity is immutable; revoke and recreate instead' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER node_guard BEFORE UPDATE ON engineering_cadnode FOR EACH ROW EXECUTE FUNCTION rt_cad_node_guard();
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['distribution','engineeringvoid','drawingjob','cadtask','erpdelivery','cadnode'] LOOP
 EXECUTE format('CREATE TRIGGER retain_history BEFORE DELETE ON engineering_%s FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
'''
class Migration(migrations.Migration):
    dependencies=[('engineering','0004_cadnode_cadtask_distribution_controlledcopy_and_more')]
    operations=[migrations.RunSQL(SQL)]
