import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0038_issue_change_draft_guards')]
    operations = [migrations.CreateModel(
        name='WorkerStatus',
        fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('service', models.CharField(max_length=20)),
            ('run_mode', models.CharField(default='service', max_length=10)),
            ('host_key', models.CharField(max_length=64)),
            ('pid', models.PositiveIntegerField()),
            ('started_at', models.DateTimeField()),
            ('last_seen_at', models.DateTimeField()),
            ('last_progress_at', models.DateTimeField(null=True)),
            ('phase', models.CharField(default='idle', max_length=20)),
            ('phase_started_at', models.DateTimeField(null=True)),
            ('phase_deadline_at', models.DateTimeField(null=True)),
            ('stopped_at', models.DateTimeField(null=True)),
            ('last_error_code', models.CharField(blank=True, max_length=40)),
            ('consecutive_errors', models.PositiveIntegerField(default=0)),
            ('reminders', models.JSONField(default=dict)),
        ],
        options={
            'indexes': [models.Index(fields=['service', '-started_at'], name='worker_service_started_idx'),
                        models.Index(fields=['service', 'host_key', '-started_at'], name='worker_local_started_idx')],
            'constraints': [models.CheckConstraint(condition=models.Q(service__in=['preview', 'engineering']), name='worker_service_known'),
                            models.CheckConstraint(condition=models.Q(run_mode__in=['service', 'once']), name='worker_mode_known'),
                            models.CheckConstraint(condition=models.Q(phase__in=['idle', 'preview', 'drawing', 'erp', 'reminders', 'stopped']), name='worker_phase_known')],
        },
    )]
