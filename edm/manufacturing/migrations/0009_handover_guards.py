from importlib import import_module
from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_mfg_flow(kind text, identity uuid) RETURNS TABLE(source_hash text, current_stage text, creator bigint, reviewer bigint, approver bigint, plan_id uuid) LANGUAGE plpgsql STABLE AS $$
BEGIN
 IF kind='plan' THEN
  RETURN QUERY SELECT r.sha256::text,CASE WHEN r.status='REVIEWING' THEN 'REVIEW' ELSE r.status::text END,(r.manifest->>'submitted_by')::bigint,r.reviewer_id::bigint,r.approver_id::bigint,i.plan_id
   FROM manufacturing_planreview r JOIN manufacturing_planiteration i ON i.id=r.iteration_id WHERE r.id=identity;
 ELSIF kind='rework' THEN
  RETURN QUERY SELECT r.sha256::text,CASE
   WHEN EXISTS(SELECT 1 FROM manufacturing_reworkrelease WHERE request_id=r.id) THEN 'RELEASED'
   WHEN EXISTS(SELECT 1 FROM manufacturing_reworkcancellation WHERE request_id=r.id) THEN 'CANCELLED'
   WHEN EXISTS(SELECT 1 FROM manufacturing_reworkdecision WHERE request_id=r.id AND NOT approve) THEN 'REJECTED'
   WHEN EXISTS(SELECT 1 FROM manufacturing_reworkdecision WHERE request_id=r.id AND stage='approve' AND approve) THEN 'APPROVED'
   WHEN EXISTS(SELECT 1 FROM manufacturing_reworkdecision WHERE request_id=r.id AND stage='review' AND approve) THEN 'APPROVAL' ELSE 'REVIEW' END,
   r.actor_id::bigint,r.reviewer_id::bigint,r.approver_id::bigint,b.plan_id FROM manufacturing_reworkrequest r JOIN manufacturing_buildbaseline b ON b.id=r.baseline_id WHERE r.id=identity;
 ELSIF kind='stop' THEN
  RETURN QUERY SELECT r.sha256::text,CASE WHEN d.id IS NULL THEN 'APPROVAL' WHEN d.approve THEN 'COMPLETED' ELSE 'REJECTED' END,
   r.requester_id::bigint,NULL::bigint,r.approver_id::bigint,i.plan_id FROM manufacturing_stoprequest r
   JOIN manufacturing_planrelease p ON p.id=r.release_id JOIN manufacturing_planreview v ON v.id=p.review_id
   JOIN manufacturing_planiteration i ON i.id=v.iteration_id LEFT JOIN manufacturing_stopdecision d ON d.request_id=r.id WHERE r.id=identity;
 END IF;
END $$;

CREATE FUNCTION rt_mfg_actor(kind text, identity uuid, node text) RETURNS bigint LANGUAGE plpgsql STABLE AS $$
DECLARE selected_actor bigint; base_actor bigint;
BEGIN
 SELECT CASE WHEN node='REVIEW' THEN reviewer ELSE approver END INTO base_actor FROM rt_mfg_flow(kind,identity);
 SELECT h.to_user_id INTO selected_actor FROM manufacturing_workflowhandover h WHERE h.stage=node AND
  ((kind='plan' AND h.review_id=identity) OR (kind='rework' AND h.rework_id=identity) OR (kind='stop' AND h.stop_id=identity)) ORDER BY h.sequence DESC LIMIT 1;
 RETURN COALESCE(selected_actor,base_actor);
END $$;

CREATE FUNCTION rt_mfg_publisher(kind text, identity uuid, actor bigint) RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE flow record;
BEGIN
 SELECT * INTO flow FROM rt_mfg_flow(kind,identity);
 IF flow.source_hash IS NULL OR actor IN (flow.creator,flow.reviewer,flow.approver) THEN RETURN false; END IF;
 IF EXISTS(SELECT 1 FROM manufacturing_workflowhandover h WHERE ((kind='plan' AND h.review_id=identity) OR (kind='rework' AND h.rework_id=identity)) AND actor IN (h.from_user_id,h.to_user_id)) THEN RETURN false; END IF;
 IF kind='plan' AND EXISTS(SELECT 1 FROM manufacturing_planreview r JOIN manufacturing_planiteration i ON i.id=r.iteration_id JOIN manufacturing_plan p ON p.id=i.plan_id WHERE r.id=identity AND actor IN (i.author_id,p.created_by_id)) THEN RETURN false; END IF;
 RETURN true;
END $$;

CREATE FUNCTION rt_mfg_handover_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE kind text; identity uuid; flow record; previous integer; current_actor bigint; other_stage text; other_original bigint; baseline_key uuid;
BEGIN
 kind:=CASE WHEN NEW.review_id IS NOT NULL THEN 'plan' WHEN NEW.rework_id IS NOT NULL THEN 'rework' ELSE 'stop' END;
 identity:=COALESCE(NEW.review_id,NEW.rework_id,NEW.stop_id);
 SELECT * INTO flow FROM rt_mfg_flow(kind,identity);
 PERFORM 1 FROM manufacturing_plan WHERE id=flow.plan_id FOR UPDATE;
 IF kind='rework' THEN
  SELECT baseline_id INTO baseline_key FROM manufacturing_reworkrequest WHERE id=identity;
  PERFORM 1 FROM manufacturing_buildbaseline WHERE id=baseline_key FOR UPDATE;
 END IF;
 SELECT * INTO flow FROM rt_mfg_flow(kind,identity);
 SELECT COALESCE(max(h.sequence),0) INTO previous FROM manufacturing_workflowhandover h WHERE h.review_id=NEW.review_id OR h.rework_id=NEW.rework_id OR h.stop_id=NEW.stop_id;
 current_actor:=rt_mfg_actor(kind,identity,NEW.stage);
 other_stage:=CASE WHEN NEW.stage='REVIEW' THEN 'APPROVAL' ELSE 'REVIEW' END;
 other_original:=CASE WHEN NEW.stage='REVIEW' THEN flow.approver ELSE flow.reviewer END;
 IF flow.source_hash IS NULL OR NEW.source_hash IS DISTINCT FROM flow.source_hash OR NEW.stage IS DISTINCT FROM flow.current_stage
  OR NEW.from_user_id IS DISTINCT FROM current_actor OR NEW.sequence<>previous+1 OR NEW.actor_id NOT IN (flow.creator,current_actor)
  OR length(trim(NEW.reason))=0 OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.to_user_id AND is_active)
  OR (kind='plan' AND EXISTS(SELECT 1 FROM manufacturing_plandecision d WHERE d.review_id=identity AND d.stage=CASE WHEN NEW.stage='REVIEW' THEN 'review' ELSE 'approve' END))
  OR NEW.to_user_id=other_original OR NEW.to_user_id=rt_mfg_actor(kind,identity,other_stage)
  OR ((NEW.stage='APPROVAL' OR kind='rework') AND NEW.to_user_id=flow.creator)
  OR EXISTS(SELECT 1 FROM manufacturing_workflowhandover h WHERE (h.review_id=NEW.review_id OR h.rework_id=NEW.rework_id OR h.stop_id=NEW.stop_id)
    AND h.stage=other_stage AND NEW.to_user_id IN (h.from_user_id,h.to_user_id))
  OR (kind='plan' AND NEW.stage='APPROVAL' AND EXISTS(SELECT 1 FROM manufacturing_planreview r JOIN manufacturing_planiteration i ON i.id=r.iteration_id JOIN manufacturing_plan p ON p.id=i.plan_id WHERE r.id=identity AND NEW.to_user_id IN (i.author_id,p.created_by_id))) THEN
  RAISE EXCEPTION 'manufacturing handover source, state or participants invalid' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_handover_insert BEFORE INSERT ON manufacturing_workflowhandover FOR EACH ROW EXECUTE FUNCTION rt_mfg_handover_guard();
CREATE TRIGGER manufacturing_handover_retain BEFORE UPDATE OR DELETE ON manufacturing_workflowhandover FOR EACH ROW EXECUTE FUNCTION rt_append_only();
'''

def function(module,name):
    sql=import_module('edm.manufacturing.migrations.'+module).SQL
    start=sql.index('FUNCTION '+name+'(')
    return 'CREATE OR REPLACE '+sql[start:sql.index('END $$;',start)+7]+'\n'

DECISION=function('0002_guards','rt_manufacturing_decision_guard').replace("r.reviewer_id=NEW.actor_id","rt_mfg_actor('plan',r.id,'REVIEW')=NEW.actor_id").replace("r.approver_id=NEW.actor_id","rt_mfg_actor('plan',r.id,'APPROVAL')=NEW.actor_id")
DECISION=DECISION.replace('BEGIN',"BEGIN\n PERFORM 1 FROM manufacturing_plan p JOIN manufacturing_planiteration i ON i.plan_id=p.id JOIN manufacturing_planreview r ON r.iteration_id=i.id WHERE r.id=NEW.review_id FOR UPDATE OF p;",1)
RELEASE=function('0002_guards','rt_manufacturing_release_guard').replace("AND (SELECT count(*)", "AND rt_mfg_publisher('plan',r.id,NEW.actor_id)\n AND (SELECT count(*)")
STOP=function('0003_null_safe_guards','rt_manufacturing_stop_guard').replace('q.approver_id=NEW.actor_id',"rt_mfg_actor('stop',q.id,'APPROVAL')=NEW.actor_id")
REWORK=function('0007_rework_guards','rt_rework_insert').replace('NEW.actor_id=r.reviewer_id',"NEW.actor_id=rt_mfg_actor('rework',r.id,'REVIEW')").replace('NEW.actor_id=r.approver_id',"NEW.actor_id=rt_mfg_actor('rework',r.id,'APPROVAL')").replace('NEW.actor_id IN (r.actor_id,r.reviewer_id,r.approver_id)',"NOT rt_mfg_publisher('rework',r.id,NEW.actor_id)")

class Migration(migrations.Migration):
    dependencies=[('manufacturing','0008_workflow_handover'),('core','0017_flow_handover_guards')]
    operations=[migrations.RunSQL(SQL+DECISION+RELEASE+STOP+REWORK,migrations.RunSQL.noop)]
