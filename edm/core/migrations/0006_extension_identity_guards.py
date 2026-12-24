from django.db import migrations

SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['core_configuration','core_migrationrow','core_uploadsession'] LOOP
 EXECUTE format('CREATE TRIGGER retain_extension_identity BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_extension_identity_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='core_configuration' THEN
  IF NEW.head_id IS NOT DISTINCT FROM OLD.head_id AND NEW.version<>OLD.version THEN
   RAISE EXCEPTION 'configuration version cannot move without a new head' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.expires,NEW.reason) IS DISTINCT FROM (OLD.expires,OLD.reason) THEN
   RAISE EXCEPTION 'upload expiration and reason are fixed' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER configuration_identity_update BEFORE UPDATE ON core_configuration FOR EACH ROW EXECUTE FUNCTION rt_extension_identity_update();
CREATE TRIGGER upload_identity_update BEFORE UPDATE ON core_uploadsession FOR EACH ROW EXECUTE FUNCTION rt_extension_identity_update();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0005_extension_guards')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
