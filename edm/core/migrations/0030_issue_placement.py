from django.db import migrations,models


class Migration(migrations.Migration):
    dependencies=[('core','0029_issue_resolution_guards')]
    operations=[migrations.AddField(model_name='drawingissue',name='placement',field=models.JSONField(default=dict))]
