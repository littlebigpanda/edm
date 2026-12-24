from django.db import migrations


SQL="""
CREATE TRIGGER title_page_origin_immutable BEFORE UPDATE OR DELETE ON core_titlepageorigin
    FOR EACH ROW EXECUTE FUNCTION rt_append_only();

CREATE FUNCTION rt_derived_sheet_origin_069() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.sha256 !~ '^[a-f0-9]{64}$' OR NOT EXISTS (
        SELECT 1 FROM core_titlereview r
        JOIN core_attachment a ON a.id=r.attachment_id
        JOIN core_blob target ON target.id=a.blob_id
        JOIN core_iteration i ON i.id=a.iteration_id
        JOIN core_revision v ON v.id=i.revision_id
        JOIN core_document d ON d.id=v.document_id
        JOIN core_titlecapture dst ON dst.id=r.capture_id
        JOIN core_titlecapture src ON src.id=NEW.source_capture_id
        JOIN core_titlesetfile f ON f.id=src.batch_source_id
        JOIN core_titleset b ON b.id=f.batch_id
        JOIN core_titlesetrecord s ON s.id=NEW.seal_id AND s.batch_id=b.id AND s.kind='SEAL'
        WHERE r.id=NEW.review_id AND a.id=NEW.attachment_id AND a.role='pdf' AND r.page=NEW.page
          AND dst.attachment_id=a.id AND dst.page=NEW.page AND dst.source_id=target.id
          AND dst.generation=r.generation AND r.generation=r.target_generation
          AND dst.status='READY' AND src.status='READY' AND dst.preview_id=src.preview_id
          AND v.status='DRAFT' AND v.head_id=i.id AND d.scope_id=b.scope_id AND d.owner_id=b.company_id
          AND b.owner_id=r.actor_id AND s.actor_id=r.actor_id AND src.requested_by_id=b.owner_id
          AND b.status='SEALED' AND NOT f.excluded AND f.attachment_id IS NULL AND f.pages>=src.page
          AND lower(right(f.filename,4))='.pdf' AND target.id<>src.source_id AND f.source_id=src.source_id
          AND f.source_hash=src.source_hash AND r.evidence->>'source'=target.sha256
          AND r.evidence->'derivation'->>'original_sha256'=src.source_hash
          AND r.evidence->'derivation'->>'source_capture'=src.id::text
          AND r.evidence->'derivation'->>'source_file'=f.id::text
          AND r.evidence->'derivation'->>'original_generation'=src.generation::text
          AND r.evidence->'derivation'->>'source_page'=src.page::text
          AND r.evidence->'derivation'->>'page'=NEW.page::text
          AND r.evidence->'set_review'->>'sha256'=s.sha256
          AND r.evidence->'set_review'->>'batch'=b.id::text
          AND r.evidence->'values'->>'code'=d.code
          AND NOT EXISTS(SELECT 1 FROM core_titlesetrecord other WHERE other.batch_id=b.id AND other.kind='DRAFT')
    ) THEN
        RAISE EXCEPTION 'invalid bound PDF page origin' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER title_page_origin_binding BEFORE INSERT ON core_titlepageorigin
    FOR EACH ROW EXECUTE FUNCTION rt_derived_sheet_origin_069();
"""

UNDO="""
LOCK TABLE core_titlepageorigin IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM core_titlepageorigin) OR EXISTS (
        SELECT 1 FROM core_titlereview WHERE evidence ? 'derivation'
    ) THEN
        RAISE EXCEPTION 'Preserve PDF page origins. Restore a matching backup.' USING ERRCODE='23514';
    END IF;
END $$;
DROP TRIGGER title_page_origin_binding ON core_titlepageorigin;
DROP FUNCTION rt_derived_sheet_origin_069();
DROP TRIGGER title_page_origin_immutable ON core_titlepageorigin;
"""


class Migration(migrations.Migration):
    dependencies=[('core','0053_title_page_origins')]
    operations=[migrations.RunSQL(SQL,reverse_sql=UNDO)]
