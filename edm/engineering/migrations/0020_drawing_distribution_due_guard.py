from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('engineering', '0019_drawing_distribution_due_notices')]
    operations = [migrations.RunSQL("""
        CREATE FUNCTION rt_drawing_dist_due_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
          member engineering_distributionrecipient%ROWTYPE;
          dist engineering_distribution%ROWTYPE;
          due engineering_distributiondeadline%ROWTYPE;
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'immutable distribution due notice' USING ERRCODE='23514';
          ELSIF TG_OP = 'UPDATE' THEN
            IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
               OR NEW.read_at IS NULL OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at) THEN
              RAISE EXCEPTION 'only first read is allowed' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
          END IF;
          SELECT * INTO STRICT member FROM engineering_distributionrecipient WHERE id=NEW.member_id;
          SELECT * INTO STRICT dist FROM engineering_distribution WHERE id=member.distribution_id FOR UPDATE;
          SELECT * INTO due FROM engineering_distributiondeadline
            WHERE distribution_id=dist.id AND stage=NEW.stage ORDER BY number DESC LIMIT 1;
          IF dist.document_release_id IS NULL OR due.id IS DISTINCT FROM NEW.deadline_id
             OR due.due_on IS NULL OR due.due_on > NEW.reminder_on OR due.created_at > NEW.created_at
             OR NEW.reminder_on <> (NEW.created_at AT TIME ZONE 'Asia/Shanghai')::date
             OR NEW.read_at IS NOT NULL
             OR (NEW.stage='RECEIVED' AND (dist.status<>'ACTIVE' OR dist.expires<=NEW.created_at))
             OR (NEW.stage='RETURNED' AND dist.status<>'RECALLED')
             OR EXISTS (SELECT 1 FROM engineering_receipt WHERE distribution_id=dist.id AND actor_id=member.user_id AND stage=NEW.stage)
          THEN RAISE EXCEPTION 'distribution due notice source mismatch' USING ERRCODE='23514'; END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER drawing_dist_due_guard BEFORE INSERT OR UPDATE OR DELETE
          ON engineering_drawingdistributionduenotice FOR EACH ROW EXECUTE FUNCTION rt_drawing_dist_due_guard();
        """, reverse_sql="""
          DROP TRIGGER drawing_dist_due_guard ON engineering_drawingdistributionduenotice;
          DROP FUNCTION rt_drawing_dist_due_guard();
        """)]

