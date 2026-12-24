from django.db import migrations

SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['manufacturing_reworkrequest','manufacturing_reworkdecision','manufacturing_reworkcancellation','manufacturing_reworkrelease'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_rework BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_rework_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r manufacturing_reworkrequest%ROWTYPE; b uuid; prior uuid; seq integer;
BEGIN
 IF TG_TABLE_NAME='manufacturing_reworkrequest' THEN
  PERFORM 1 FROM manufacturing_buildbaseline WHERE id=NEW.baseline_id FOR UPDATE;
  IF NOT EXISTS(SELECT 1 FROM manufacturing_buildbaseline b JOIN manufacturing_effectivity e ON e.plan_id=b.plan_id WHERE b.id=NEW.baseline_id AND e.id=NEW.target_id) OR
    NEW.actor_id IN (NEW.reviewer_id,NEW.approver_id) OR NEW.reviewer_id=NEW.approver_id OR
    (NEW.previous_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM manufacturing_reworkrelease x WHERE x.id=NEW.previous_id AND x.baseline_id=NEW.baseline_id)) THEN
    RAISE EXCEPTION 'rework target/participants/previous invalid' USING ERRCODE='23514'; END IF;
  RETURN NEW;
 END IF;
 SELECT baseline_id INTO b FROM manufacturing_reworkrequest WHERE id=NEW.request_id;
 PERFORM 1 FROM manufacturing_buildbaseline WHERE id=b FOR UPDATE;
 SELECT * INTO r FROM manufacturing_reworkrequest WHERE id=NEW.request_id;
 IF EXISTS(SELECT 1 FROM manufacturing_reworkrelease WHERE request_id=r.id) OR
   EXISTS(SELECT 1 FROM manufacturing_reworkcancellation WHERE request_id=r.id) THEN
   RAISE EXCEPTION 'rework already closed' USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='manufacturing_reworkcancellation' THEN
  IF NEW.actor_id<>r.actor_id THEN RAISE EXCEPTION 'only requester may cancel' USING ERRCODE='23514'; END IF;
  RETURN NEW;
 END IF;
 IF TG_TABLE_NAME='manufacturing_reworkdecision' THEN
  IF EXISTS(SELECT 1 FROM manufacturing_reworkdecision WHERE request_id=r.id AND NOT approve) OR
   NOT ((NEW.stage='review' AND NEW.actor_id=r.reviewer_id) OR
        (NEW.stage='approve' AND NEW.actor_id=r.approver_id AND EXISTS(SELECT 1 FROM manufacturing_reworkdecision WHERE request_id=r.id AND stage='review' AND approve))) THEN
   RAISE EXCEPTION 'rework stage/actor invalid' USING ERRCODE='23514'; END IF;
  RETURN NEW;
 END IF;
 SELECT id,number INTO prior,seq FROM manufacturing_reworkrelease WHERE baseline_id=b ORDER BY number DESC LIMIT 1;
 IF NEW.baseline_id<>b OR NEW.number<>COALESCE(seq,0)+1 OR r.previous_id IS DISTINCT FROM prior OR
   NEW.actor_id IN (r.actor_id,r.reviewer_id,r.approver_id) OR
   (SELECT count(*) FROM manufacturing_reworkdecision WHERE request_id=r.id AND approve AND stage IN ('review','approve'))<>2 OR
   EXISTS(SELECT 1 FROM manufacturing_stopdecision d JOIN manufacturing_stoprequest q ON q.id=d.request_id
     JOIN manufacturing_effectivity e ON e.release_id=q.release_id WHERE e.id=r.target_id AND d.approve) THEN
   RAISE EXCEPTION 'rework release chain/approval/target invalid' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rework_request_insert BEFORE INSERT ON manufacturing_reworkrequest FOR EACH ROW EXECUTE FUNCTION rt_rework_insert();
CREATE TRIGGER rework_decision_insert BEFORE INSERT ON manufacturing_reworkdecision FOR EACH ROW EXECUTE FUNCTION rt_rework_insert();
CREATE TRIGGER rework_cancellation_insert BEFORE INSERT ON manufacturing_reworkcancellation FOR EACH ROW EXECUTE FUNCTION rt_rework_insert();
CREATE TRIGGER rework_release_insert BEFORE INSERT ON manufacturing_reworkrelease FOR EACH ROW EXECUTE FUNCTION rt_rework_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('manufacturing','0006_reworkrelease_reworkrequest_reworkrelease_request_and_more'),('core','0005_extension_guards')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
