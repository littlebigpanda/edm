from django.db import migrations


class Migration(migrations.Migration):
    dependencies=[('core','0047_title_block_review')]
    operations=[migrations.RunSQL("""
        CREATE FUNCTION rt_capture_source_064() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='UPDATE' AND (
             OLD.source_id IS DISTINCT FROM NEW.source_id OR OLD.source_hash<>NEW.source_hash
             OR OLD.attachment_id IS DISTINCT FROM NEW.attachment_id OR OLD.filename<>NEW.filename
             OR OLD.intake_scope_id IS DISTINCT FROM NEW.intake_scope_id
             OR OLD.intake_key IS DISTINCT FROM NEW.intake_key OR OLD.id<>NEW.id
             OR OLD.attachment_id IS NOT NULL AND OLD.page<>NEW.page
             OR OLD.intake_key IS NOT NULL AND OLD.requested_by_id<>NEW.requested_by_id
             OR OLD.status IN ('ACCEPTED','DISMISSED')) THEN
              RAISE EXCEPTION 'title capture source is immutable' USING ERRCODE='23514';
          END IF;
          IF NOT EXISTS(SELECT 1 FROM core_blob b WHERE b.id=NEW.source_id AND b.sha256=NEW.source_hash)
             OR NEW.attachment_id IS NOT NULL AND NOT EXISTS(
              SELECT 1 FROM core_attachment a WHERE a.id=NEW.attachment_id
                AND a.blob_id=NEW.source_id AND a.name=NEW.filename) THEN
              RAISE EXCEPTION 'title source mismatch' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER title_capture_source BEFORE INSERT OR UPDATE ON core_titlecapture
          FOR EACH ROW EXECUTE FUNCTION rt_capture_source_064();

        CREATE FUNCTION rt_review_binding_064() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NOT EXISTS(
             SELECT 1 FROM core_titlecapture j
             JOIN core_attachment a ON a.id=NEW.attachment_id AND a.blob_id=j.source_id
             JOIN core_iteration i ON i.id=a.iteration_id
             JOIN core_revision r ON r.id=i.revision_id
             JOIN core_document d ON d.id=r.document_id
             LEFT JOIN core_attachment original ON original.id=j.attachment_id
             LEFT JOIN core_iteration oi ON oi.id=original.iteration_id
             LEFT JOIN core_revision original_revision ON original_revision.id=oi.revision_id
             WHERE j.id=NEW.capture_id AND j.page=NEW.page AND j.generation=NEW.generation
               AND j.status='READY' AND j.filename=a.name AND r.head_id=i.id AND r.status='DRAFT'
               AND (original_revision.document_id=d.id OR
                 j.attachment_id IS NULL AND j.intake_scope_id=d.scope_id AND j.requested_by_id=NEW.actor_id)
               AND EXISTS(SELECT 1 FROM core_titlecapture dest WHERE dest.attachment_id=a.id
                  AND dest.page=j.page AND dest.generation=NEW.target_generation AND dest.status='READY')
           ) THEN RAISE EXCEPTION 'title review mismatch' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER title_review_binding BEFORE INSERT ON core_titlereview
          FOR EACH ROW EXECUTE FUNCTION rt_review_binding_064();
        CREATE TRIGGER title_review_immutable BEFORE UPDATE OR DELETE ON core_titlereview
          FOR EACH ROW EXECUTE FUNCTION rt_append_only();
    """, """
        DROP TRIGGER title_review_immutable ON core_titlereview;
        DROP TRIGGER title_review_binding ON core_titlereview;
        DROP FUNCTION rt_review_binding_064();
        DROP TRIGGER title_capture_source ON core_titlecapture;
        DROP FUNCTION rt_capture_source_064();
    """)]
