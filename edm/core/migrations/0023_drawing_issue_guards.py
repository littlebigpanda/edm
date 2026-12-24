from django.db import migrations

SQL=r'''
CREATE TRIGGER drawing_issue_immutable BEFORE UPDATE OR DELETE ON core_drawingissue
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER drawing_issue_event_immutable BEFORE UPDATE OR DELETE ON core_drawingissueevent
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_drawing_issue_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE doc_key uuid;
BEGIN
 SELECT v.document_id INTO doc_key FROM core_release r JOIN core_revision v ON v.id=r.revision_id WHERE r.id=NEW.release_id;
 PERFORM 1 FROM core_document WHERE id=doc_key FOR UPDATE;
 IF NOT EXISTS(SELECT 1 FROM core_document d JOIN core_release r ON r.id=d.current_release_id
   JOIN core_revision v ON v.id=r.revision_id WHERE d.id=doc_key AND r.id=NEW.release_id AND v.status='RELEASED')
   OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.creator_id AND is_active)
   OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.assignee_id AND is_active)
   OR NEW.priority NOT IN ('NORMAL','HIGH') OR length(btrim(NEW.title))=0 OR length(btrim(NEW.description))=0
   OR NEW.request_hash !~ '^[0-9a-f]{64}$' THEN
   RAISE EXCEPTION 'drawing issue must bind current formal release and valid original evidence' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER drawing_issue_insert BEFORE INSERT ON core_drawingissue FOR EACH ROW EXECUTE FUNCTION rt_drawing_issue_insert();

CREATE FUNCTION rt_drawing_issue_event_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE original core_drawingissue%ROWTYPE; previous core_drawingissueevent%ROWTYPE;
 old_state text; next_state text; old_actor bigint; old_due date; old_sequence integer;
BEGIN
 SELECT * INTO original FROM core_drawingissue WHERE id=NEW.issue_id FOR UPDATE;
 SELECT * INTO previous FROM core_drawingissueevent WHERE issue_id=NEW.issue_id ORDER BY sequence DESC LIMIT 1;
 IF previous.id IS NULL THEN old_state='OPEN';old_actor=original.assignee_id;old_due=original.due_date;old_sequence=0;
 ELSE old_state=previous.state;old_actor=previous.assignee_id;old_due=previous.due_date;old_sequence=previous.sequence; END IF;
 next_state=CASE NEW.action WHEN 'START' THEN 'IN_PROGRESS' WHEN 'RESOLVE' THEN 'RESOLVED'
   WHEN 'CLOSE' THEN 'CLOSED' WHEN 'REOPEN' THEN 'OPEN' ELSE old_state END;
 IF original.id IS NULL OR NEW.sequence<>old_sequence+1 OR NEW.sequence>200 OR NEW.state IS DISTINCT FROM next_state
   OR length(btrim(NEW.text))=0 OR NEW.request_hash !~ '^[0-9a-f]{64}$'
   OR NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.actor_id AND is_active)
   OR NEW.action NOT IN ('COMMENT','ASSIGN','START','RESOLVE','CLOSE','REOPEN')
   OR (NEW.action<>'ASSIGN' AND (NEW.assignee_id IS DISTINCT FROM old_actor OR NEW.due_date IS DISTINCT FROM old_due))
   OR (NEW.action='ASSIGN' AND NOT EXISTS(SELECT 1 FROM auth_user WHERE id=NEW.assignee_id AND is_active))
   OR (NEW.action IN ('START','RESOLVE') AND NEW.actor_id<>old_actor)
   OR (NEW.action='START' AND old_state<>'OPEN')
   OR (NEW.action='RESOLVE' AND old_state NOT IN ('OPEN','IN_PROGRESS'))
   OR (NEW.action='CLOSE' AND old_state<>'RESOLVED')
   OR (NEW.action='REOPEN' AND old_state NOT IN ('RESOLVED','CLOSED'))
   OR (old_state='CLOSED' AND NEW.action<>'REOPEN') THEN
   RAISE EXCEPTION 'drawing issue event sequence or state transition mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER drawing_issue_event_insert BEFORE INSERT ON core_drawingissueevent FOR EACH ROW EXECUTE FUNCTION rt_drawing_issue_event_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0022_drawing_issues')]
    operations=[migrations.RunSQL(SQL)]
