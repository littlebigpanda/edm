import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('engineering', '0020_drawing_distribution_due_guard'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='PaperCopy',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('serial', models.CharField(max_length=64, unique=True)),
                ('manifest', models.JSONField()),
                ('output', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.blob')),
                ('key', models.UUIDField()),
                ('request_sha256', models.CharField(max_length=64)),
                ('reason', models.CharField(max_length=500)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='paper_copies', to='engineering.distributionrecipient')),
            ],
        ),
        migrations.CreateModel(
            name='PaperCopyEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('stage', models.CharField(max_length=12)),
                ('key', models.UUIDField()),
                ('request_sha256', models.CharField(max_length=64)),
                ('reason', models.CharField(max_length=500)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('copy', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='engineering.papercopy')),
            ],
        ),
        migrations.AddConstraint(
            model_name='papercopy',
            constraint=models.UniqueConstraint(fields=('actor', 'key'), name='paper_issue_request'),
        ),
        migrations.AddConstraint(
            model_name='papercopyevent',
            constraint=models.UniqueConstraint(fields=('actor', 'key'), name='paper_event_request'),
        ),
        migrations.AddConstraint(
            model_name='papercopyevent',
            constraint=models.UniqueConstraint(fields=('copy', 'stage'), name='paper_event_once'),
        ),
        migrations.AddConstraint(
            model_name='papercopyevent',
            constraint=models.CheckConstraint(condition=models.Q(('stage__in', ['ISSUED','SIGNED','RETURNED','CANCELLED'])), name='paper_event_stage'),
        ),
        migrations.RunSQL("""
            CREATE TRIGGER paper_copy_immutable BEFORE UPDATE OR DELETE ON engineering_papercopy
              FOR EACH ROW EXECUTE FUNCTION rt_append_only();
            CREATE TRIGGER paper_copy_event_immutable BEFORE UPDATE OR DELETE ON engineering_papercopyevent
              FOR EACH ROW EXECUTE FUNCTION rt_append_only();
            CREATE FUNCTION rt_paper_event_sequence() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE receiver integer; latest text;
            BEGIN
              SELECT m.user_id INTO STRICT receiver FROM engineering_papercopy c
                JOIN engineering_distributionrecipient m ON m.id=c.member_id WHERE c.id=NEW.copy_id FOR UPDATE OF c;
              SELECT stage INTO latest FROM engineering_papercopyevent WHERE copy_id=NEW.copy_id ORDER BY id DESC LIMIT 1;
              IF (NEW.stage IN ('ISSUED','CANCELLED') AND latest IS NOT NULL)
                OR (NEW.stage='SIGNED' AND (latest IS DISTINCT FROM 'ISSUED' OR NEW.actor_id<>receiver))
                OR (NEW.stage='RETURNED' AND COALESCE(latest,'') NOT IN ('ISSUED','SIGNED'))
                OR length(trim(NEW.reason))=0
                THEN RAISE EXCEPTION 'inconsistent physical copy event' USING ERRCODE='23514'; END IF;
              RETURN NEW;
            END $$;
            CREATE TRIGGER paper_copy_event_sequence BEFORE INSERT ON engineering_papercopyevent
              FOR EACH ROW EXECUTE FUNCTION rt_paper_event_sequence();
        """, reverse_sql="""
            DROP TRIGGER paper_copy_event_sequence ON engineering_papercopyevent;
            DROP FUNCTION rt_paper_event_sequence();
            DROP TRIGGER paper_copy_event_immutable ON engineering_papercopyevent;
            DROP TRIGGER paper_copy_immutable ON engineering_papercopy;
        """),
    ]
