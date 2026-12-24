import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0048_title_block_guards'),
        ('engineering', '0021_paper_copies'),
    ]

    operations = [
        migrations.CreateModel(
            name='DistributionExchange',
            fields=[
                ('source', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='exchange', serialize=False, to='engineering.distribution')),
                ('audit', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='distribution_exchanges', to='core.auditevent')),
                ('replacement', models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='incoming_exchange', to='engineering.distribution')),
            ],
        ),
        migrations.RunSQL("""
            CREATE TRIGGER distribution_exchange_immutable BEFORE UPDATE OR DELETE
                ON engineering_distributionexchange FOR EACH ROW EXECUTE FUNCTION rt_append_only();
            CREATE FUNCTION rt_distribution_exchange_source() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE
                original engineering_distribution%ROWTYPE;
                target engineering_distribution%ROWTYPE;
                event core_auditevent%ROWTYPE;
                doc_id uuid;
            BEGIN
                SELECT * INTO STRICT original FROM engineering_distribution WHERE id=NEW.source_id FOR UPDATE;
                SELECT * INTO STRICT event FROM core_auditevent WHERE id=NEW.audit_id;
                IF original.document_release_id IS NULL OR original.status <> 'RECALLED'
                   OR event.action <> 'distribution.exchange' OR event.result <> 'ok' OR event.actor_id IS NULL
                   OR NOT COALESCE((event.detail->'rows') @> jsonb_build_array(jsonb_build_object(
                        'source_id', NEW.source_id, 'replacement_id', NEW.replacement_id)), false)
                THEN RAISE EXCEPTION 'invalid drawing recall receipt' USING ERRCODE='23514'; END IF;
                IF NEW.replacement_id IS NULL THEN RETURN NEW; END IF;
                SELECT * INTO STRICT target FROM engineering_distribution WHERE id=NEW.replacement_id FOR UPDATE;
                SELECT v.document_id INTO STRICT doc_id FROM core_release r JOIN core_revision v ON v.id=r.revision_id
                    WHERE r.id=original.document_release_id AND v.status IN ('SUPERSEDED', 'VOID');
                IF target.status <> 'ACTIVE' OR target.document_release_id IS NULL
                   OR target.created_by_id <> event.actor_id OR target.expires IS DISTINCT FROM original.expires
                   OR target.document_release_id=original.document_release_id
                   OR NOT EXISTS (SELECT 1 FROM core_document d JOIN core_release r ON d.current_release_id=r.id
                         JOIN core_revision v ON r.revision_id=v.id
                         WHERE d.id=doc_id AND v.document_id=d.id AND v.status='RELEASED' AND r.id=target.document_release_id)
                   OR NOT EXISTS (SELECT 1 FROM engineering_distributionrecipient WHERE distribution_id=target.id)
                   OR EXISTS (SELECT user_id FROM engineering_distributionrecipient WHERE distribution_id=target.id
                              EXCEPT SELECT user_id FROM engineering_distributionrecipient WHERE distribution_id=original.id)
                THEN RAISE EXCEPTION 'invalid drawing exchange target' USING ERRCODE='23514'; END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER distribution_exchange_source BEFORE INSERT ON engineering_distributionexchange
                FOR EACH ROW EXECUTE FUNCTION rt_distribution_exchange_source();
        """, reverse_sql="""
            LOCK TABLE engineering_distributionexchange IN ACCESS EXCLUSIVE MODE;
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM engineering_distributionexchange) THEN
                    RAISE EXCEPTION 'Existing drawing exchange evidence: restore the matching full recovery set'
                        USING ERRCODE='23514';
                END IF;
            END $$;
            DROP TRIGGER distribution_exchange_source ON engineering_distributionexchange;
            DROP FUNCTION rt_distribution_exchange_source();
            DROP TRIGGER distribution_exchange_immutable ON engineering_distributionexchange;
        """),
    ]
