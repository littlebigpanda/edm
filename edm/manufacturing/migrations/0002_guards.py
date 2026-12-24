from django.db import migrations

SQL = r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['planiteration','planrelease','effectivity','buildbaseline','plandecision','stoprequest','stopdecision'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON manufacturing_%s FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE TRIGGER retain_plan BEFORE DELETE ON manufacturing_plan FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER retain_review BEFORE DELETE ON manufacturing_planreview FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_manufacturing_plan_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-ARRAY['head_id','latest_release_id','version']) IS DISTINCT FROM (to_jsonb(NEW)-ARRAY['head_id','latest_release_id','version'])
 OR NEW.version<OLD.version THEN RAISE EXCEPTION 'manufacturing identity is fixed' USING ERRCODE='23514'; END IF;
 IF NEW.head_id IS DISTINCT FROM OLD.head_id THEN
   IF EXISTS(SELECT 1 FROM manufacturing_planreview WHERE iteration_id=OLD.head_id AND status IN ('REVIEWING','APPROVAL','APPROVED'))
   OR NOT EXISTS(SELECT 1 FROM manufacturing_planiteration WHERE id=NEW.head_id AND plan_id=NEW.id) THEN
   RAISE EXCEPTION 'manufacturing head frozen or foreign' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.latest_release_id IS DISTINCT FROM OLD.latest_release_id AND NOT EXISTS(
   SELECT 1 FROM manufacturing_planrelease r JOIN manufacturing_planreview v ON r.review_id=v.id
   JOIN manufacturing_planiteration i ON v.iteration_id=i.id WHERE r.id=NEW.latest_release_id AND i.plan_id=NEW.id AND i.id=NEW.head_id
 ) THEN RAISE EXCEPTION 'foreign manufacturing release' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_plan_guard BEFORE UPDATE ON manufacturing_plan FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_plan_guard();

CREATE FUNCTION rt_manufacturing_review_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
   IF NEW.status<>'REVIEWING' OR NEW.reviewer_id=NEW.approver_id OR NOT EXISTS(
     SELECT 1 FROM manufacturing_planiteration i JOIN manufacturing_plan p ON i.plan_id=p.id
     WHERE i.id=NEW.iteration_id AND p.head_id=i.id AND i.author_id<>NEW.approver_id
     AND NEW.manifest->'content'=i.content AND NEW.manifest->>'iteration_sha256'=i.sha256
     AND NEW.manifest->>'iteration_id'=i.id::text AND NEW.manifest->>'plan_id'=p.id::text
     AND (NEW.manifest->>'reviewer_id')::bigint=NEW.reviewer_id AND (NEW.manifest->>'approver_id')::bigint=NEW.approver_id
   ) THEN RAISE EXCEPTION 'manufacturing review must bind exact content and actors' USING ERRCODE='23514'; END IF;
 ELSE
   IF to_jsonb(OLD)-'status' IS DISTINCT FROM to_jsonb(NEW)-'status' THEN RAISE EXCEPTION 'review snapshot immutable' USING ERRCODE='23514'; END IF;
   IF OLD.status<>NEW.status AND NOT (
     (OLD.status='REVIEWING' AND NEW.status IN ('APPROVAL','REJECTED','CANCELLED')) OR
     (OLD.status='APPROVAL' AND NEW.status IN ('APPROVED','REJECTED','CANCELLED')) OR
     (OLD.status='APPROVED' AND NEW.status IN ('RELEASED','CANCELLED'))
   ) THEN RAISE EXCEPTION 'invalid manufacturing review transition' USING ERRCODE='23514'; END IF;
   IF NEW.status='RELEASED' AND NOT EXISTS(SELECT 1 FROM manufacturing_planrelease WHERE review_id=NEW.id) THEN
     RAISE EXCEPTION 'manufacturing release evidence missing' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_review_guard BEFORE INSERT OR UPDATE ON manufacturing_planreview FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_review_guard();

CREATE FUNCTION rt_manufacturing_decision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM manufacturing_planreview r WHERE r.id=NEW.review_id AND (
 (NEW.stage='review' AND r.reviewer_id=NEW.actor_id AND r.status='REVIEWING') OR
 (NEW.stage='approve' AND r.approver_id=NEW.actor_id AND r.status='APPROVAL' AND EXISTS(
 SELECT 1 FROM manufacturing_plandecision d WHERE d.review_id=r.id AND d.stage='review' AND d.approve))
 )) THEN RAISE EXCEPTION 'manufacturing decision actor or stage invalid' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_decision_guard BEFORE INSERT ON manufacturing_plandecision FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_decision_guard();

CREATE FUNCTION rt_manufacturing_release_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM manufacturing_planreview r JOIN manufacturing_planiteration i ON r.iteration_id=i.id
 JOIN manufacturing_plan p ON i.plan_id=p.id WHERE r.id=NEW.review_id AND r.status='APPROVED' AND p.head_id=i.id
 AND (SELECT count(*) FROM manufacturing_plandecision d WHERE d.review_id=r.id AND d.approve)=2
 ) THEN RAISE EXCEPTION 'manufacturing release requires approved fixed head' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_release_guard BEFORE INSERT ON manufacturing_planrelease FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_release_guard();

CREATE FUNCTION rt_manufacturing_window_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE expected jsonb;
BEGIN
 PERFORM 1 FROM manufacturing_plan WHERE id=NEW.plan_id FOR UPDATE;
 SELECT i.content->'windows'->NEW.position INTO expected FROM manufacturing_planrelease r
 JOIN manufacturing_planreview v ON r.review_id=v.id JOIN manufacturing_planiteration i ON v.iteration_id=i.id
 WHERE r.id=NEW.release_id AND i.plan_id=NEW.plan_id;
 IF expected IS NULL OR expected->'selection' IS DISTINCT FROM NEW.selection OR expected->>'configuration_key'<>NEW.configuration_key
 OR (expected->>'first')::bigint<>NEW.first OR (expected->>'last')::bigint<>NEW.last THEN
 RAISE EXCEPTION 'effectivity must match approved snapshot' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM manufacturing_effectivity e WHERE e.plan_id=NEW.plan_id AND e.configuration_key=NEW.configuration_key
 AND e.first<=NEW.last AND e.last>=NEW.first AND NOT EXISTS(
 SELECT 1 FROM manufacturing_stoprequest q JOIN manufacturing_stopdecision d ON d.request_id=q.id
 WHERE q.release_id=e.release_id AND d.approve)) THEN
 RAISE EXCEPTION 'manufacturing effectivity overlap' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_window_guard BEFORE INSERT ON manufacturing_effectivity FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_window_guard();

CREATE FUNCTION rt_manufacturing_build_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM manufacturing_plan WHERE id=NEW.plan_id FOR UPDATE;
 IF NOT EXISTS(SELECT 1 FROM manufacturing_effectivity w JOIN manufacturing_plan p ON w.plan_id=p.id WHERE w.id=NEW.window_id
 AND w.plan_id=NEW.plan_id AND w.configuration_key=NEW.configuration_key AND NEW.unit_number BETWEEN w.first AND w.last
 AND (p.axis='LOT' OR NEW.quantity=1)
 AND NEW.manifest->>'window_id'=w.id::text AND NEW.manifest->>'plan_id'=p.id::text
 AND NEW.manifest->>'release_id'=w.release_id::text AND NEW.manifest->>'configuration_key'=w.configuration_key
 AND NEW.manifest->'selection'=w.selection AND (NEW.manifest->>'unit_number')::bigint=NEW.unit_number
 AND (NEW.manifest->>'quantity')::bigint=NEW.quantity
 AND NOT EXISTS(SELECT 1 FROM manufacturing_stoprequest q JOIN manufacturing_stopdecision d ON d.request_id=q.id
 WHERE q.release_id=w.release_id AND d.approve)) THEN
 RAISE EXCEPTION 'manufacturing build must bind active exact effectivity' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_build_guard BEFORE INSERT ON manufacturing_buildbaseline FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_build_guard();

CREATE FUNCTION rt_manufacturing_stop_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='manufacturing_stoprequest' THEN
   IF NEW.requester_id=NEW.approver_id OR NEW.manifest->>'release_id'<>NEW.release_id::text
   OR (NEW.manifest->>'approver_id')::bigint<>NEW.approver_id OR NEW.manifest->>'reason'<>NEW.reason THEN
   RAISE EXCEPTION 'manufacturing stop snapshot invalid' USING ERRCODE='23514'; END IF;
 ELSE
   PERFORM 1 FROM manufacturing_plan p JOIN manufacturing_planiteration i ON i.plan_id=p.id
   JOIN manufacturing_planreview v ON v.iteration_id=i.id JOIN manufacturing_planrelease r ON r.review_id=v.id
   JOIN manufacturing_stoprequest q ON q.release_id=r.id WHERE q.id=NEW.request_id FOR UPDATE OF p;
   IF NOT EXISTS(SELECT 1 FROM manufacturing_stoprequest q WHERE q.id=NEW.request_id AND q.approver_id=NEW.actor_id) THEN
   RAISE EXCEPTION 'manufacturing stop actor invalid' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_stop_request_guard BEFORE INSERT ON manufacturing_stoprequest FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_stop_guard();
CREATE TRIGGER manufacturing_stop_decision_guard BEFORE INSERT ON manufacturing_stopdecision FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_stop_guard();
'''

class Migration(migrations.Migration):
    dependencies = [('manufacturing', '0001_initial')]
    operations = [migrations.RunSQL(SQL)]
