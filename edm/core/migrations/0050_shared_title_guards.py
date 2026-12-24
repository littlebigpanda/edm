from django.db import migrations


SQL = """
CREATE TRIGGER title_standard_immutable BEFORE UPDATE OR DELETE ON core_titlestandard
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER title_standard_history BEFORE UPDATE OR DELETE ON core_titlestandardrevision
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER title_set_history BEFORE UPDATE OR DELETE ON core_titlesetrecord
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER title_set_retain BEFORE DELETE ON core_titleset
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER title_set_file_retain BEFORE DELETE ON core_titlesetfile
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_standard_insert_067() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
    PERFORM id FROM core_titlestandard WHERE id=NEW.standard_id FOR UPDATE;
    SELECT COALESCE(MAX(number),0)+1 INTO n FROM core_titlestandardrevision WHERE standard_id=NEW.standard_id;
    IF NEW.number<>n OR NEW.sha256 !~ '^[a-f0-9]{64}$' OR NEW.request_hash !~ '^[a-f0-9]{64}$'
       OR length(trim(NEW.reason))=0 THEN
        RAISE EXCEPTION 'invalid title standard revision' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_standard_sequence BEFORE INSERT ON core_titlestandardrevision
    FOR EACH ROW EXECUTE FUNCTION rt_standard_insert_067();

CREATE FUNCTION rt_titleset_change_067() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (to_jsonb(NEW)-ARRAY['status','version','rules','updated']) IS DISTINCT FROM
       (to_jsonb(OLD)-ARRAY['status','version','rules','updated'])
       OR NEW.version<>OLD.version+1
       OR OLD.status='SEALED' AND (NEW.status<>'SEALED' OR NEW.rules IS DISTINCT FROM OLD.rules
          OR EXISTS (SELECT 1 FROM core_titlesetrecord WHERE batch_id=OLD.id AND kind='DRAFT')) THEN
        RAISE EXCEPTION 'invalid set transition' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_set_change BEFORE UPDATE ON core_titleset FOR EACH ROW EXECUTE FUNCTION rt_titleset_change_067();

CREATE FUNCTION rt_titleset_record_067() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b core_titleset%ROWTYPE; n integer;
BEGIN
    SELECT * INTO STRICT b FROM core_titleset WHERE id=NEW.batch_id FOR UPDATE;
    SELECT COALESCE(MAX(number),0)+1 INTO n FROM core_titlesetrecord WHERE batch_id=NEW.batch_id;
    IF NEW.number<>n OR b.version<>n OR b.owner_id<>NEW.actor_id
       OR NEW.sha256 !~ '^[a-f0-9]{64}$' OR NEW.request_hash !~ '^[a-f0-9]{64}$'
       OR length(trim(NEW.reason))=0 OR (n=1)<>(NEW.kind='START')
       OR NEW.kind NOT IN ('START','EDIT','ADD','REMOVE','PAUSE','RESUME','RULES','RETRY','SEAL','DRAFT')
       OR (NEW.kind IN ('SEAL','DRAFT'))<>(b.status='SEALED')
       OR NEW.kind='DRAFT' AND NOT EXISTS (SELECT 1 FROM core_titlesetrecord WHERE batch_id=b.id AND kind='SEAL')
       OR (NEW.kind='EDIT')<>(NEW.capture_id IS NOT NULL)
       OR (NEW.capture_id IS NULL)<>(NEW.generation IS NULL)
       OR NEW.capture_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM core_titlecapture j JOIN core_titlesetfile f ON f.id=j.batch_source_id
           WHERE j.id=NEW.capture_id AND f.batch_id=b.id AND NOT f.excluded
             AND j.generation=NEW.generation AND j.status='READY') THEN
        RAISE EXCEPTION 'invalid title set evidence' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_set_sequence BEFORE INSERT ON core_titlesetrecord
    FOR EACH ROW EXECUTE FUNCTION rt_titleset_record_067();

CREATE FUNCTION rt_titleset_file_067() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b core_titleset%ROWTYPE;
BEGIN
    SELECT * INTO STRICT b FROM core_titleset WHERE id=NEW.batch_id;
    IF b.status='SEALED' OR NOT EXISTS(SELECT 1 FROM core_blob WHERE id=NEW.source_id AND sha256=NEW.source_hash)
       OR TG_OP='UPDATE' AND ((to_jsonb(NEW)-ARRAY['pages','excluded']) IS DISTINCT FROM
          (to_jsonb(OLD)-ARRAY['pages','excluded']) OR OLD.excluded OR OLD.pages>0 AND OLD.pages<>NEW.pages)
       OR NEW.attachment_id IS NOT NULL AND NOT EXISTS(
           SELECT 1 FROM core_attachment a JOIN core_iteration i ON a.iteration_id=i.id
           JOIN core_revision r ON r.id=i.revision_id JOIN core_document d ON d.id=r.document_id
           WHERE a.id=NEW.attachment_id AND a.name=NEW.filename AND a.blob_id=NEW.source_id AND d.scope_id=b.scope_id)
       OR NEW.intake_id IS NOT NULL AND NOT EXISTS(
           SELECT 1 FROM core_titlecapture WHERE id=NEW.intake_id AND source_id=NEW.source_id
           AND filename=NEW.filename AND intake_scope_id=b.scope_id AND requested_by_id=b.owner_id
           AND batch_source_id IS NULL AND attachment_id IS NULL)
       THEN RAISE EXCEPTION 'title set source mismatch' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_set_file_change BEFORE INSERT OR UPDATE ON core_titlesetfile
    FOR EACH ROW EXECUTE FUNCTION rt_titleset_file_067();

CREATE FUNCTION rt_titleset_page_067() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.batch_source_id IS NULL THEN RETURN OLD; END IF;
        RAISE EXCEPTION 'retain title set pages' USING ERRCODE='23514';
    END IF;
    IF TG_OP='UPDATE' AND (OLD.batch_source_id IS DISTINCT FROM NEW.batch_source_id OR
                           OLD.batch_source_id IS NOT NULL AND OLD.page<>NEW.page) THEN
        RAISE EXCEPTION 'title set page binding is immutable' USING ERRCODE='23514';
    END IF;
    IF NEW.batch_source_id IS NOT NULL AND (
       NEW.attachment_id IS NOT NULL OR NEW.status IN ('DISMISSED','ACCEPTED') OR NOT EXISTS(
         SELECT 1 FROM core_titlesetfile f JOIN core_titleset b ON f.batch_id=b.id
         WHERE f.id=NEW.batch_source_id AND b.status<>'SEALED' AND NOT f.excluded
           AND f.source_id=NEW.source_id AND f.filename=NEW.filename AND (NEW.page=1 OR NEW.page<=f.pages)
           AND b.owner_id=NEW.requested_by_id AND b.scope_id=NEW.intake_scope_id)) THEN
        RAISE EXCEPTION 'invalid title set page' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_set_page_change BEFORE INSERT OR UPDATE OR DELETE ON core_titlecapture
    FOR EACH ROW EXECUTE FUNCTION rt_titleset_page_067();
"""

UNDO = """
LOCK TABLE core_titleset, core_titlestandard IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM core_titleset) OR EXISTS(SELECT 1 FROM core_titlestandard) THEN
        RAISE EXCEPTION 'Preserve shared templates and sets: restore a complete recovery set' USING ERRCODE='23514';
    END IF;
END $$;
DROP TRIGGER title_set_page_change ON core_titlecapture;
DROP FUNCTION rt_titleset_page_067();
DROP TRIGGER title_set_file_change ON core_titlesetfile;
DROP FUNCTION rt_titleset_file_067();
DROP TRIGGER title_set_sequence ON core_titlesetrecord;
DROP FUNCTION rt_titleset_record_067();
DROP TRIGGER title_set_change ON core_titleset;
DROP FUNCTION rt_titleset_change_067();
DROP TRIGGER title_standard_sequence ON core_titlestandardrevision;
DROP FUNCTION rt_standard_insert_067();
DROP TRIGGER title_set_file_retain ON core_titlesetfile;
DROP TRIGGER title_set_retain ON core_titleset;
DROP TRIGGER title_set_history ON core_titlesetrecord;
DROP TRIGGER title_standard_history ON core_titlestandardrevision;
DROP TRIGGER title_standard_immutable ON core_titlestandard;
"""


class Migration(migrations.Migration):
    dependencies = [('core', '0049_shared_title_sets')]
    operations = [migrations.RunSQL(SQL, reverse_sql=UNDO)]
