from django.db import migrations

SQL=r'''
CREATE TRIGGER issue_change_draft_immutable BEFORE UPDATE OR DELETE ON core_drawingissuechangedraft
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_issue_draft_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e core_drawingissueevent%ROWTYPE; c engineering_changeset%ROWTYPE;
 doc uuid; work_doc uuid; work_rev bigint;
BEGIN
 SELECT * INTO e FROM core_drawingissueevent WHERE id=NEW.event_id;
 PERFORM 1 FROM core_drawingissue WHERE id=e.issue_id FOR UPDATE;
 SELECT * INTO c FROM engineering_changeset WHERE id=NEW.change_id;
 SELECT r.document_id INTO doc FROM core_drawingissue i JOIN core_release p ON p.id=i.release_id
  JOIN core_revision r ON r.id=p.revision_id WHERE i.id=NEW.issue_id;
 SELECT revision_id INTO work_rev FROM core_iteration WHERE id=NEW.iteration_id;
 SELECT document_id INTO work_doc FROM core_revision WHERE id=NEW.revision_id;
 IF e.id IS NULL OR e.action<>'COMMENT' OR e.issue_id<>NEW.issue_id OR e.resolution_release_id IS NOT NULL
  OR c.id IS NULL OR c.created_by_id<>e.actor_id OR c.status<>'DRAFT' OR c.created_at<e.created_at
  OR work_rev IS DISTINCT FROM NEW.revision_id OR work_doc IS DISTINCT FROM doc
  OR (SELECT version FROM core_document WHERE id=doc)<>NEW.document_version
  OR (SELECT lock_owner_id FROM core_document WHERE id=doc) IS NOT NULL
  OR NOT EXISTS(SELECT 1 FROM core_revision r WHERE r.id=NEW.revision_id AND r.head_id=NEW.iteration_id
    AND r.status='DRAFT' AND r.number=(SELECT max(number) FROM core_revision WHERE document_id=doc))
  OR EXISTS(SELECT 1 FROM core_snapshot WHERE iteration_id=NEW.iteration_id)
  OR NEW.payload->>'revision_id' IS DISTINCT FROM NEW.revision_id::text
  OR NEW.payload->>'iteration_id' IS DISTINCT FROM NEW.iteration_id::text
  OR NEW.payload->'document_version' IS DISTINCT FROM to_jsonb(NEW.document_version)
  OR NEW.payload->>'title' IS DISTINCT FROM c.title OR NEW.payload->>'reason' IS DISTINCT FROM c.reason
  OR NEW.payload->'test_only' IS DISTINCT FROM to_jsonb(c.test_only)
  OR (SELECT count(*) FROM jsonb_object_keys(NEW.payload))<>6
  OR NOT EXISTS(SELECT 1 FROM engineering_changemember WHERE change_id=c.id AND document_revision_id=NEW.revision_id)
  OR (SELECT count(*) FROM core_drawingissuechangedraft WHERE issue_id=NEW.issue_id)>=10
  OR EXISTS(SELECT 1 FROM core_drawingissuechangedraft o JOIN engineering_changeset x ON x.id=o.change_id
    WHERE o.issue_id=NEW.issue_id AND x.status IN ('DRAFT','REVIEW','APPROVAL','APPROVED'))
  OR EXISTS(SELECT 1 FROM core_drawingissuechangelink WHERE event_id=e.id)
  OR EXISTS(SELECT 1 FROM core_drawingissuechangewithdrawal WHERE event_id=e.id)
  OR EXISTS(SELECT 1 FROM core_drawingissueevidence WHERE event_id=e.id)
  OR EXISTS(SELECT 1 FROM core_drawingissueevidencewithdrawal WHERE event_id=e.id) THEN
  RAISE EXCEPTION 'invalid issue-origin change draft' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_change_draft_insert BEFORE INSERT ON core_drawingissuechangedraft
 FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_insert();
CREATE FUNCTION rt_issue_draft_other_kind() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM core_drawingissuechangedraft WHERE event_id=NEW.event_id) THEN
  RAISE EXCEPTION 'issue-origin draft comment must be distinct' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER issue_link_draft_kind BEFORE INSERT ON core_drawingissuechangelink FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_other_kind();
CREATE TRIGGER issue_withdrawal_draft_kind BEFORE INSERT ON core_drawingissuechangewithdrawal FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_other_kind();
CREATE TRIGGER issue_image_draft_kind BEFORE INSERT ON core_drawingissueevidence FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_other_kind();
CREATE TRIGGER issue_image_withdrawal_draft_kind BEFORE INSERT ON core_drawingissueevidencewithdrawal FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_other_kind();
CREATE FUNCTION rt_issue_draft_member_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid;
BEGIN
 target=CASE WHEN TG_OP='INSERT' THEN NEW.change_id ELSE OLD.change_id END;
 IF EXISTS(SELECT 1 FROM core_drawingissuechangedraft o JOIN core_revision r ON r.id=o.revision_id
  WHERE (o.change_id=target OR (TG_OP='UPDATE' AND o.change_id=NEW.change_id)) AND NOT EXISTS(SELECT 1 FROM engineering_changemember m JOIN core_revision v ON v.id=m.document_revision_id
   WHERE m.change_id=target AND v.document_id=r.document_id)) THEN
  RAISE EXCEPTION 'issue-origin change must retain source document' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER issue_draft_member_guard AFTER DELETE OR UPDATE OR INSERT ON engineering_changemember
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION rt_issue_draft_member_guard();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0037_issue_change_drafts')]
    operations=[migrations.RunSQL(SQL)]
