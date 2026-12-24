from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('core','0042_drawing_approval_deadlines')]
    operations = [migrations.RunSQL("""
      CREATE TRIGGER drawing_approval_deadline_immutable BEFORE UPDATE OR DELETE ON core_drawingapprovaldeadline
        FOR EACH ROW EXECUTE FUNCTION rt_append_only();

      CREATE FUNCTION rt_approval_deadline_insert() RETURNS trigger LANGUAGE plpgsql AS $$
      DECLARE a core_approval%ROWTYPE; manifest jsonb;
      BEGIN
        SELECT * INTO STRICT a FROM core_approval WHERE id=NEW.approval_id FOR UPDATE;
        SELECT s.manifest INTO STRICT manifest FROM core_snapshot s WHERE s.id=a.snapshot_id;
        IF manifest ? 'engineering' OR (manifest->'workflow'->>'submitted_by')::bigint <> NEW.actor_id
           OR a.status NOT IN ('REVIEW','APPROVAL') OR (a.status='APPROVAL' AND NEW.stage<>'APPROVAL') THEN
          RAISE EXCEPTION 'invalid drawing deadline source' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER drawing_approval_deadline_insert BEFORE INSERT ON core_drawingapprovaldeadline
        FOR EACH ROW EXECUTE FUNCTION rt_approval_deadline_insert();

      CREATE FUNCTION rt_approval_due_guard() RETURNS trigger LANGUAGE plpgsql AS $$
      DECLARE d core_drawingapprovaldeadline%ROWTYPE; s text; latest bigint; generation integer;
      BEGIN
        IF TG_OP='DELETE' THEN
          RAISE EXCEPTION 'immutable drawing approval notice' USING ERRCODE='23514';
        ELSIF TG_OP='UPDATE' THEN
          IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
             OR NEW.read_at IS NULL OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at) THEN
            RAISE EXCEPTION 'only first read can be recorded' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END IF;
        SELECT * INTO STRICT d FROM core_drawingapprovaldeadline WHERE id=NEW.deadline_id;
        SELECT status INTO STRICT s FROM core_approval WHERE id=d.approval_id FOR UPDATE;
        SELECT max(id) INTO latest FROM core_drawingapprovaldeadline WHERE approval_id=d.approval_id AND stage=d.stage;
        SELECT coalesce(max(sequence),0) INTO generation FROM core_flowhandover WHERE approval_id=d.approval_id;
        IF s<>d.stage OR latest<>d.id OR generation<>NEW.assignment_version OR d.due_on IS NULL
           OR rt_flow_actor(d.approval_id,NULL::uuid,s) IS DISTINCT FROM NEW.recipient_id
           OR NEW.reminder_on<>(NEW.created_at AT TIME ZONE 'Asia/Shanghai')::date
           OR d.due_on>NEW.reminder_on OR d.created_at>NEW.created_at OR NEW.read_at IS NOT NULL
           OR EXISTS(SELECT 1 FROM core_flowhandover WHERE approval_id=d.approval_id AND created_at>NEW.created_at)
           OR EXISTS(SELECT 1 FROM core_decision WHERE approval_id=d.approval_id AND created_at>NEW.created_at) THEN
          RAISE EXCEPTION 'drawing approval notice source mismatch' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER drawing_approval_due_guard BEFORE INSERT OR UPDATE OR DELETE ON core_drawingapprovalduenotice
        FOR EACH ROW EXECUTE FUNCTION rt_approval_due_guard();
      """, reverse_sql="""
      DROP TRIGGER drawing_approval_due_guard ON core_drawingapprovalduenotice;
      DROP FUNCTION rt_approval_due_guard();
      DROP TRIGGER drawing_approval_deadline_insert ON core_drawingapprovaldeadline;
      DROP FUNCTION rt_approval_deadline_insert();
      DROP TRIGGER drawing_approval_deadline_immutable ON core_drawingapprovaldeadline;
      """)]

