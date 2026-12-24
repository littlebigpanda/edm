"""Read-only database and file checks for an isolated restored instance."""
import io
import json
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


def inspect_restored(manifest):
    executor=MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):raise ValueError('恢复库与配套应用迁移不一致，不能自动升级后冒充原恢复结果')
    counts=manifest['row_counts']
    tables={name for name in connection.introspection.table_names() if name.startswith(('core_','engineering_','manufacturing_','auth_','django_'))}
    if tables!=set(counts):raise ValueError('恢复库数据表集合与清单不一致')
    def compare_counts():
        with connection.cursor() as cursor:
            for table,expected in counts.items():
                cursor.execute('SELECT count(*) FROM '+connection.ops.quote_name(table))
                if cursor.fetchone()[0]!=expected:raise ValueError('恢复库数据表行数与清单不一致')
    compare_counts();stream=io.StringIO()
    call_command('verify_integrity',stdout=stream)
    integrity=json.loads(stream.getvalue())
    if integrity['errors']:raise ValueError('恢复库文件或业务依据完整性异常')
    compare_counts()
    return {'row_count_tables_verified':len(tables),'checked_blobs':integrity['checked_blobs'],
            'integrity_error_count':0,'schema_matches':True,'database_writes':False,
            'login_or_business_acceptance_performed':False}
