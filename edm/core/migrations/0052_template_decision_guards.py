from django.db import migrations


SQL = """
CREATE TRIGGER title_standard_action_history BEFORE UPDATE OR DELETE ON core_titlestandardaction
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_template_decision_068() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p core_titlestandardaction%ROWTYPE; last_number integer;
BEGIN
    PERFORM id FROM core_scope WHERE id=NEW.scope_id FOR UPDATE;
    IF length(trim(NEW.reason))=0 OR NEW.sha256 !~ '^[0-9a-f]{64}$' OR NEW.request_hash !~ '^[0-9a-f]{64}$'
       OR (NEW.kind='POLICY')<>(NEW.policy_number IS NOT NULL)
       OR (NEW.kind IN ('APPROVE','RETURN','WITHDRAW'))<>(NEW.request_id IS NOT NULL)
       OR (NEW.kind='APPROVE')<>(NEW.revision_id IS NOT NULL)
       OR (NEW.kind='POLICY' AND NEW.standard_id IS NOT NULL)
       OR NEW.standard_id IS NOT NULL AND NOT EXISTS(
            SELECT 1 FROM core_titlestandard s WHERE s.id=NEW.standard_id
            AND s.scope_id=NEW.scope_id AND s.company_id=NEW.company_id)
    THEN RAISE EXCEPTION 'invalid title standard action' USING ERRCODE='23514'; END IF;
    IF NEW.kind='POLICY' THEN
        SELECT COALESCE(MAX(policy_number),0) INTO last_number FROM core_titlestandardaction
            WHERE company_id=NEW.company_id AND scope_id=NEW.scope_id;
        IF NEW.policy_number<>last_number+1 OR jsonb_typeof(NEW.content->'required') IS DISTINCT FROM 'boolean'
        THEN RAISE EXCEPTION 'invalid template policy' USING ERRCODE='23514'; END IF;
    ELSIF NEW.kind='SUBMIT' THEN
        IF jsonb_typeof(NEW.content->'template') IS DISTINCT FROM 'object'
           OR (NEW.content->>'operation'='create')<>(NEW.standard_id IS NULL)
           OR COALESCE(NEW.content->>'operation','') NOT IN ('create','update','restore','enable')
        THEN RAISE EXCEPTION 'invalid template request' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT * INTO STRICT p FROM core_titlestandardaction WHERE id=NEW.request_id FOR UPDATE;
        IF p.kind<>'SUBMIT' OR p.company_id<>NEW.company_id OR p.scope_id<>NEW.scope_id
           OR (NEW.kind='WITHDRAW')<>(p.actor_id=NEW.actor_id)
           OR p.sha256 IS DISTINCT FROM NEW.content->>'request_hash'
           OR (NEW.kind<>'APPROVE' AND p.standard_id IS DISTINCT FROM NEW.standard_id)
           OR NEW.kind='APPROVE' AND NOT EXISTS(
                SELECT 1 FROM core_titlestandardrevision r JOIN core_titlestandard s ON s.id=r.standard_id
                WHERE r.id=NEW.revision_id AND r.standard_id=NEW.standard_id AND r.actor_id=p.actor_id
                AND r.content=p.content->'template' AND r.number=(p.content->>'base_version')::int+1
                AND r.reason=p.reason AND r.sha256=NEW.content->>'revision_hash'
                AND (p.standard_id=r.standard_id OR p.standard_id IS NULL AND s.creator_id=p.actor_id AND r.number=1))
        THEN RAISE EXCEPTION 'invalid template decision' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_standard_action_insert BEFORE INSERT ON core_titlestandardaction
    FOR EACH ROW EXECUTE FUNCTION rt_template_decision_068();
"""

UNDO = """
LOCK TABLE core_titlestandardaction IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM core_titlestandardaction) THEN
        RAISE EXCEPTION 'Preserve title approval records and restore matching application' USING ERRCODE='23514';
    END IF;
END $$;
DROP TRIGGER title_standard_action_insert ON core_titlestandardaction;
DROP FUNCTION rt_template_decision_068();
DROP TRIGGER title_standard_action_history ON core_titlestandardaction;
"""


class Migration(migrations.Migration):
    dependencies = [('core', '0051_template_review')]
    operations = [migrations.RunSQL(SQL, reverse_sql=UNDO)]
