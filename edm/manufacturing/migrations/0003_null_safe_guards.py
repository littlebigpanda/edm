from django.db import migrations

SQL = r'''
CREATE OR REPLACE FUNCTION rt_manufacturing_window_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE expected jsonb;
BEGIN
 PERFORM 1 FROM manufacturing_plan WHERE id=NEW.plan_id FOR UPDATE;
 SELECT i.content->'windows'->NEW.position INTO expected FROM manufacturing_planrelease r
 JOIN manufacturing_planreview v ON r.review_id=v.id JOIN manufacturing_planiteration i ON v.iteration_id=i.id
 WHERE r.id=NEW.release_id AND i.plan_id=NEW.plan_id;
 IF expected IS NULL OR expected->'selection' IS DISTINCT FROM NEW.selection OR expected->>'configuration_key' IS DISTINCT FROM NEW.configuration_key
 OR (expected->>'first')::bigint IS DISTINCT FROM NEW.first OR (expected->>'last')::bigint IS DISTINCT FROM NEW.last THEN
 RAISE EXCEPTION 'effectivity must match approved snapshot' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM manufacturing_effectivity e WHERE e.plan_id=NEW.plan_id AND e.configuration_key=NEW.configuration_key
 AND e.first<=NEW.last AND e.last>=NEW.first AND NOT EXISTS(
 SELECT 1 FROM manufacturing_stoprequest q JOIN manufacturing_stopdecision d ON d.request_id=q.id
 WHERE q.release_id=e.release_id AND d.approve)) THEN
 RAISE EXCEPTION 'manufacturing effectivity overlap' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION rt_manufacturing_stop_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='manufacturing_stoprequest' THEN
   IF NEW.requester_id=NEW.approver_id OR NEW.manifest->>'release_id' IS DISTINCT FROM NEW.release_id::text
   OR (NEW.manifest->>'approver_id')::bigint IS DISTINCT FROM NEW.approver_id OR NEW.manifest->>'reason' IS DISTINCT FROM NEW.reason THEN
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
'''

class Migration(migrations.Migration):
    dependencies = [('manufacturing','0002_guards')]
    operations = [migrations.RunSQL(SQL)]
