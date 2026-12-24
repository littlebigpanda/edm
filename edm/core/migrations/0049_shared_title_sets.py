import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0048_title_block_guards'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TitleSetRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('kind', models.CharField(max_length=12)),
                ('generation', models.UUIDField(null=True)),
                ('reason', models.CharField(max_length=500)),
                ('payload', models.JSONField()),
                ('key', models.UUIDField()),
                ('request_hash', models.CharField(max_length=64)),
                ('sha256', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='TitleStandard',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='TitleStandardRevision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('content', models.JSONField()),
                ('sha256', models.CharField(max_length=64)),
                ('reason', models.CharField(max_length=500)),
                ('key', models.UUIDField()),
                ('request_hash', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='TitleSet',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120)),
                ('rules', models.JSONField()),
                ('config', models.JSONField()),
                ('version', models.PositiveIntegerField(default=1)),
                ('status', models.CharField(default='OPEN', max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('company', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.company')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('scope', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.scope')),
            ],
        ),
        migrations.CreateModel(
            name='TitleSetFile',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('position', models.PositiveIntegerField()),
                ('source_hash', models.CharField(max_length=64)),
                ('filename', models.CharField(max_length=240)),
                ('pages', models.PositiveIntegerField(default=0)),
                ('excluded', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('attachment', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='core.attachment')),
                ('batch', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='files', to='core.titleset')),
                ('intake', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='set_references', to='core.titlecapture')),
                ('source', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.blob')),
            ],
        ),
        migrations.AddField(
            model_name='titlecapture',
            name='batch_source',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='captures', to='core.titlesetfile'),
        ),
        migrations.AddConstraint(
            model_name='titlecapture',
            constraint=models.UniqueConstraint(fields=('batch_source', 'page'), name='title_set_file_page'),
        ),
        migrations.AddField(
            model_name='titlesetrecord',
            name='actor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='titlesetrecord',
            name='batch',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='core.titleset'),
        ),
        migrations.AddField(
            model_name='titlesetrecord',
            name='capture',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='set_events', to='core.titlecapture'),
        ),
        migrations.AddField(
            model_name='titlestandard',
            name='company',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.company'),
        ),
        migrations.AddField(
            model_name='titlestandard',
            name='creator',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='titlestandard',
            name='scope',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.scope'),
        ),
        migrations.AddField(
            model_name='titlestandardrevision',
            name='actor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='titlestandardrevision',
            name='standard',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='revisions', to='core.titlestandard'),
        ),
        migrations.AddIndex(
            model_name='titleset',
            index=models.Index(fields=['owner', 'company', '-updated'], name='title_sets_owner'),
        ),
        migrations.AddConstraint(
            model_name='titleset',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('OPEN', 'PAUSED', 'SEALED'))), name='title_set_status'),
        ),
        migrations.AddConstraint(
            model_name='titlesetfile',
            constraint=models.UniqueConstraint(fields=('batch', 'position'), name='title_set_position'),
        ),
        migrations.AddConstraint(
            model_name='titlesetfile',
            constraint=models.CheckConstraint(condition=models.Q(('pages__lte', 300), ('position__gte', 1)), name='title_set_bounds'),
        ),
        migrations.AddConstraint(
            model_name='titlesetfile',
            constraint=models.CheckConstraint(condition=models.Q(('attachment', None), ('intake', None), _connector='OR'), name='title_set_origin'),
        ),
        migrations.AddIndex(
            model_name='titlesetrecord',
            index=models.Index(fields=['capture', 'generation', '-number'], name='title_set_edits'),
        ),
        migrations.AddConstraint(
            model_name='titlesetrecord',
            constraint=models.UniqueConstraint(fields=('batch', 'number'), name='title_set_rev'),
        ),
        migrations.AddConstraint(
            model_name='titlesetrecord',
            constraint=models.UniqueConstraint(fields=('actor', 'key'), name='title_set_receipt'),
        ),
        migrations.AddConstraint(
            model_name='titlesetrecord',
            constraint=models.UniqueConstraint(condition=models.Q(('kind__in', ('SEAL', 'DRAFT'))), fields=('batch', 'kind'), name='title_set_final'),
        ),
        migrations.AddIndex(
            model_name='titlestandard',
            index=models.Index(fields=['company', 'scope'], name='title_standard_scope'),
        ),
        migrations.AddConstraint(
            model_name='titlestandardrevision',
            constraint=models.UniqueConstraint(fields=('standard', 'number'), name='title_std_rev'),
        ),
        migrations.AddConstraint(
            model_name='titlestandardrevision',
            constraint=models.UniqueConstraint(fields=('actor', 'key'), name='title_std_receipt'),
        ),
    ]
