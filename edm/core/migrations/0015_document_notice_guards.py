from django.db import migrations

SQL=r'''
CREATE FUNCTION rt_document_notice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.kind='RELEASED' THEN
  IF NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON v.id=r.revision_id
    JOIN core_document d ON d.id=v.document_id
    WHERE r.id=NEW.release_id AND r.actor_id=NEW.actor_id AND v.status='RELEASED' AND d.current_release_id=r.id) THEN
   RAISE EXCEPTION 'notice must bind current publication' USING ERRCODE='23514'; END IF;
 ELSIF NEW.kind='VOID' THEN
  IF NOT EXISTS(SELECT 1 FROM core_release r JOIN core_revision v ON v.id=r.revision_id
    JOIN core_voidrequest q ON q.release_id=r.id
    WHERE r.id=NEW.release_id AND v.status='VOID' AND q.status='APPROVED' AND q.approver_id=NEW.actor_id) THEN
   RAISE EXCEPTION 'notice must bind approved void' USING ERRCODE='23514'; END IF;
 ELSE RAISE EXCEPTION 'invalid document notice kind' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER document_notice_insert BEFORE INSERT ON core_documentnotice FOR EACH ROW EXECUTE FUNCTION rt_document_notice_guard();
CREATE TRIGGER document_notice_retain BEFORE UPDATE OR DELETE ON core_documentnotice FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER document_notice_read_retain BEFORE UPDATE OR DELETE ON core_documentnoticeread FOR EACH ROW EXECUTE FUNCTION rt_append_only();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0014_document_notices')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
