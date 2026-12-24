from django.db import migrations
SQL=r'''
CREATE FUNCTION rt_engineering_iteration() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE state text;
BEGIN
 IF TG_TABLE_NAME='engineering_itemiteration' THEN SELECT status INTO state FROM engineering_itemrevision WHERE id=NEW.revision_id;
 ELSE SELECT status INTO state FROM engineering_bomrevision WHERE id=NEW.revision_id; END IF;
 IF state<>'DRAFT' THEN RAISE EXCEPTION 'cannot append to a frozen engineering revision' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER iteration_guard BEFORE INSERT ON engineering_itemiteration FOR EACH ROW EXECUTE FUNCTION rt_engineering_iteration();
CREATE TRIGGER iteration_guard BEFORE INSERT ON engineering_bomiteration FOR EACH ROW EXECUTE FUNCTION rt_engineering_iteration();
CREATE FUNCTION rt_frozen_membership() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM engineering_engineeringsnapshot s JOIN engineering_changeset c ON c.id=s.change_id WHERE s.id=NEW.snapshot_id AND c.status<>'DRAFT') THEN
 RAISE EXCEPTION 'snapshot membership is frozen' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER frozen_member_guard BEFORE INSERT ON engineering_frozenmember FOR EACH ROW EXECUTE FUNCTION rt_frozen_membership();
'''
class Migration(migrations.Migration):
    dependencies=[('engineering','0002_guards')]
    operations=[migrations.RunSQL(SQL)]
