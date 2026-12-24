from django.db import migrations

SQL=r'''
CREATE TRIGGER distribution_deadline_immutable BEFORE UPDATE OR DELETE ON engineering_distributiondeadline
FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_distribution_deadline_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d engineering_distribution%ROWTYPE; expected_number integer;
BEGIN
 SELECT * INTO d FROM engineering_distribution WHERE id=NEW.distribution_id FOR UPDATE;
 SELECT COALESCE(MAX(number),0)+1 INTO expected_number FROM engineering_distributiondeadline WHERE distribution_id=NEW.distribution_id;
 IF NEW.number<>expected_number OR length(trim(NEW.reason))=0 OR NEW.request_sha256 !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'Invalid distribution deadline evidence' USING ERRCODE='23514'; END IF;
 IF (NEW.stage='RECEIVED' AND (d.status<>'ACTIVE' OR (d.expires IS NOT NULL AND d.expires<=clock_timestamp())))
    OR (NEW.stage='RETURNED' AND d.status<>'RECALLED') THEN
  RAISE EXCEPTION 'Deadline stage does not match distribution' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS (SELECT 1 FROM engineering_distributionrecipient p WHERE p.distribution_id=d.id
  AND NOT EXISTS(SELECT 1 FROM engineering_receipt r WHERE r.distribution_id=d.id AND r.actor_id=p.user_id AND r.stage=NEW.stage)) THEN
  RAISE EXCEPTION 'No outstanding distribution action' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER distribution_deadline_insert BEFORE INSERT ON engineering_distributiondeadline
FOR EACH ROW EXECUTE FUNCTION rt_distribution_deadline_insert();
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0011_distribution_deadlines')]
    operations=[migrations.RunSQL(SQL,reverse_sql='DROP TRIGGER distribution_deadline_insert ON engineering_distributiondeadline; DROP FUNCTION rt_distribution_deadline_insert(); DROP TRIGGER distribution_deadline_immutable ON engineering_distributiondeadline;')]
