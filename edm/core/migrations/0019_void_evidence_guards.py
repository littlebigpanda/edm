from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_void_request_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE sender bigint; master uuid; valid boolean;
BEGIN
 IF TG_TABLE_NAME='core_voidrequest' THEN
  sender=NEW.requester_id;
  SELECT v.document_id INTO master FROM core_release r JOIN core_revision v ON v.id=r.revision_id WHERE r.id=NEW.release_id;
  PERFORM 1 FROM core_document WHERE id=master FOR UPDATE;
  SELECT d.current_release_id=r.id AND v.status='RELEASED' INTO valid FROM core_release r
   JOIN core_revision v ON v.id=r.revision_id JOIN core_document d ON d.id=v.document_id WHERE r.id=NEW.release_id;
  IF NEW.status<>'PENDING' OR EXISTS(SELECT 1 FROM core_voidrequest WHERE release_id=NEW.release_id AND status='PENDING') THEN
   RAISE EXCEPTION 'invalid or duplicate pending document void' USING ERRCODE='23514'; END IF;
 ELSE
  sender=NEW.requested_by_id;
  IF NEW.item_revision_id IS NOT NULL THEN
   SELECT item_id INTO master FROM engineering_itemrevision WHERE id=NEW.item_revision_id;
   PERFORM 1 FROM engineering_item WHERE id=master FOR UPDATE;
   SELECT i.current_revision_id=r.id AND r.status='RELEASED' INTO valid FROM engineering_itemrevision r JOIN engineering_item i ON i.id=r.item_id WHERE r.id=NEW.item_revision_id;
  ELSE
   SELECT bom_id INTO master FROM engineering_bomrevision WHERE id=NEW.bom_revision_id;
   PERFORM 1 FROM engineering_bom WHERE id=master FOR UPDATE;
   SELECT b.current_revision_id=r.id AND r.status='RELEASED' INTO valid FROM engineering_bomrevision r JOIN engineering_bom b ON b.id=r.bom_id WHERE r.id=NEW.bom_revision_id;
  END IF;
  IF NEW.status<>'REQUESTED' OR EXISTS(SELECT 1 FROM engineering_engineeringvoid WHERE status='REQUESTED' AND (item_revision_id=NEW.item_revision_id OR bom_revision_id=NEW.bom_revision_id))
    OR NEW.impact->>'object_id'<>master::text OR NEW.impact->>'revision_id'<>COALESCE(NEW.item_revision_id,NEW.bom_revision_id)::text
    OR NEW.impact->>'reason'<>NEW.reason OR NEW.impact->>'kind'<>(CASE WHEN NEW.item_revision_id IS NOT NULL THEN 'item' ELSE 'bom' END)
  THEN RAISE EXCEPTION 'invalid or duplicate pending engineering void' USING ERRCODE='23514'; END IF;
 END IF;
 IF NOT COALESCE(valid,false) OR sender=NEW.approver_id OR length(btrim(NEW.reason))=0
  OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=sender AND is_active)
  OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.approver_id AND is_active)
 THEN RAISE EXCEPTION 'invalid void request' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER document_void_request_insert BEFORE INSERT ON core_voidrequest FOR EACH ROW EXECUTE FUNCTION rt_void_request_insert_guard();
CREATE TRIGGER engineering_void_request_insert BEFORE INSERT ON engineering_engineeringvoid FOR EACH ROW EXECUTE FUNCTION rt_void_request_insert_guard();

CREATE FUNCTION rt_void_context(d bigint,e uuid) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE value jsonb; master uuid;
BEGIN
 IF d IS NOT NULL THEN
  SELECT v.document_id INTO master FROM core_voidrequest q JOIN core_release r ON r.id=q.release_id JOIN core_revision v ON v.id=r.revision_id WHERE q.id=d;
  PERFORM 1 FROM core_document WHERE id=master FOR UPDATE;
  PERFORM 1 FROM core_voidrequest WHERE id=d FOR UPDATE;
  SELECT jsonb_build_object('status',q.status,'sender',q.requester_id,'original',q.approver_id,'hash',s.sha256,
    'current',doc.current_release_id=r.id AND v.status='RELEASED') INTO value
   FROM core_voidrequest q JOIN core_release r ON r.id=q.release_id JOIN core_revision v ON v.id=r.revision_id
   JOIN core_document doc ON doc.id=v.document_id JOIN core_snapshot s ON s.id=r.snapshot_id WHERE q.id=d;
 ELSE
  SELECT COALESCE(ir.item_id,br.bom_id) INTO master FROM engineering_engineeringvoid q
   LEFT JOIN engineering_itemrevision ir ON ir.id=q.item_revision_id LEFT JOIN engineering_bomrevision br ON br.id=q.bom_revision_id WHERE q.id=e;
  IF EXISTS(SELECT 1 FROM engineering_engineeringvoid WHERE id=e AND item_revision_id IS NOT NULL) THEN
   PERFORM 1 FROM engineering_item WHERE id=master FOR UPDATE;
  ELSE PERFORM 1 FROM engineering_bom WHERE id=master FOR UPDATE; END IF;
  PERFORM 1 FROM engineering_engineeringvoid WHERE id=e FOR UPDATE;
  SELECT jsonb_build_object('status',q.status,'sender',q.requested_by_id,'original',q.approver_id,'hash',q.sha256,
   'current',CASE WHEN q.item_revision_id IS NOT NULL THEN i.current_revision_id=ir.id AND ir.status='RELEASED' ELSE b.current_revision_id=br.id AND br.status='RELEASED' END) INTO value
   FROM engineering_engineeringvoid q LEFT JOIN engineering_itemrevision ir ON ir.id=q.item_revision_id
   LEFT JOIN engineering_item i ON i.id=ir.item_id LEFT JOIN engineering_bomrevision br ON br.id=q.bom_revision_id
   LEFT JOIN engineering_bom b ON b.id=br.bom_id WHERE q.id=e;
 END IF;
 RETURN value;
END $$;

CREATE FUNCTION rt_void_actor(d bigint,e uuid,original bigint) RETURNS bigint LANGUAGE sql AS $$
 SELECT COALESCE((SELECT to_user_id FROM core_voidhandover WHERE (d IS NOT NULL AND document_request_id=d) OR (e IS NOT NULL AND engineering_request_id=e) ORDER BY sequence DESC LIMIT 1),original);
$$;

CREATE FUNCTION rt_void_handover_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ctx jsonb; actor bigint; last integer;
BEGIN
 ctx=rt_void_context(NEW.document_request_id,NEW.engineering_request_id);
 actor=rt_void_actor(NEW.document_request_id,NEW.engineering_request_id,(ctx->>'original')::bigint);
 SELECT COALESCE(MAX(sequence),0) INTO last FROM core_voidhandover WHERE
  (NEW.document_request_id IS NOT NULL AND document_request_id=NEW.document_request_id) OR
  (NEW.engineering_request_id IS NOT NULL AND engineering_request_id=NEW.engineering_request_id);
 IF ctx IS NULL OR ctx->>'status' NOT IN ('PENDING','REQUESTED') OR NEW.source_hash<>ctx->>'hash'
   OR NEW.sequence<>last+1 OR NEW.from_user_id<>actor OR NEW.to_user_id=actor OR NEW.to_user_id=(ctx->>'sender')::bigint
   OR NEW.actor_id NOT IN (actor,(ctx->>'sender')::bigint) OR length(btrim(NEW.reason))=0 OR length(btrim(NEW.key))=0
   OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.to_user_id AND is_active)
   OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.actor_id AND is_active)
   OR EXISTS(SELECT 1 FROM core_documentvoiddecision WHERE request_id=NEW.document_request_id)
   OR EXISTS(SELECT 1 FROM engineering_voiddecision WHERE request_id=NEW.engineering_request_id)
 THEN RAISE EXCEPTION 'invalid void handover' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER void_handover_insert BEFORE INSERT ON core_voidhandover FOR EACH ROW EXECUTE FUNCTION rt_void_handover_guard();
CREATE TRIGGER void_handover_retain BEFORE UPDATE OR DELETE ON core_voidhandover FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_void_decision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ctx jsonb; d bigint; e uuid; actor bigint;
BEGIN
 IF TG_TABLE_NAME='core_documentvoiddecision' THEN d=NEW.request_id; ELSE e=NEW.request_id; END IF;
 ctx=rt_void_context(d,e);actor=rt_void_actor(d,e,(ctx->>'original')::bigint);
 IF ctx IS NULL OR ctx->>'status' NOT IN ('PENDING','REQUESTED') OR NEW.actor_id<>actor OR NEW.actor_id=(ctx->>'sender')::bigint
   OR length(btrim(NEW.comment))=0 OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.actor_id AND is_active)
   OR (NEW.approve AND NOT COALESCE((ctx->>'current')::boolean,false))
 THEN RAISE EXCEPTION 'invalid void decision' USING ERRCODE='23514'; END IF;
 IF d IS NOT NULL AND to_jsonb(NEW)->>'source_hash'<>ctx->>'hash' THEN RAISE EXCEPTION 'void decision source mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER document_void_decision_insert BEFORE INSERT ON core_documentvoiddecision FOR EACH ROW EXECUTE FUNCTION rt_void_decision_guard();
CREATE TRIGGER engineering_void_decision_insert BEFORE INSERT ON engineering_voiddecision FOR EACH ROW EXECUTE FUNCTION rt_void_decision_guard();
CREATE TRIGGER document_void_decision_retain BEFORE UPDATE OR DELETE ON core_documentvoiddecision FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_document_void_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-'status') IS DISTINCT FROM (to_jsonb(NEW)-'status') OR (OLD.status<>'PENDING' AND NEW.status<>OLD.status)
  OR (NEW.status<>OLD.status AND NOT EXISTS(SELECT 1 FROM core_documentvoiddecision WHERE request_id=NEW.id AND (CASE WHEN approve THEN 'APPROVED' ELSE 'REJECTED' END)=NEW.status))
 THEN RAISE EXCEPTION 'document void evidence is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER document_void_guard BEFORE UPDATE ON core_voidrequest FOR EACH ROW EXECUTE FUNCTION rt_document_void_guard();
CREATE TRIGGER document_void_retain BEFORE DELETE ON core_voidrequest FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE OR REPLACE FUNCTION rt_engineering_void_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(OLD)-'status') IS DISTINCT FROM (to_jsonb(NEW)-'status') OR (OLD.status<>'REQUESTED' AND NEW.status<>OLD.status)
  OR (NEW.status<>OLD.status AND NOT EXISTS(SELECT 1 FROM engineering_voiddecision WHERE request_id=NEW.id AND (CASE WHEN approve THEN 'VOID' ELSE 'REJECTED' END)=NEW.status))
 THEN RAISE EXCEPTION 'void request evidence is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION rt_document_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.kind='RELEASED' THEN
  IF NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON v.id=r.revision_id
    JOIN core_document d ON d.id=v.document_id WHERE r.id=NEW.release_id AND r.actor_id=NEW.actor_id AND v.status='RELEASED' AND d.current_release_id=r.id) THEN
   RAISE EXCEPTION 'notice must bind current publication' USING ERRCODE='23514'; END IF;
 ELSIF NEW.kind='VOID' THEN
  IF NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON v.id=r.revision_id
    JOIN core_voidrequest q ON q.release_id=r.id JOIN core_documentvoiddecision d ON d.request_id=q.id
    WHERE r.id=NEW.release_id AND v.status='VOID' AND q.status='APPROVED' AND d.approve AND d.actor_id=NEW.actor_id) THEN
   RAISE EXCEPTION 'notice must bind approved void decision' USING ERRCODE='23514'; END IF;
 ELSE RAISE EXCEPTION 'invalid document notice kind' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
'''

class Migration(migrations.Migration):
    dependencies=[('core','0018_void_handover_evidence')]
    operations=[migrations.RunSQL(SQL)]
