from django.db import migrations

SQL = r'''
CREATE TRIGGER immutable_reference BEFORE UPDATE OR DELETE ON manufacturing_planreference FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE FUNCTION rt_manufacturing_reference_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.kind NOT IN ('SOURCE','CANDIDATE') OR EXISTS(
 SELECT 1 FROM manufacturing_planiteration i JOIN manufacturing_plan p ON p.id=i.plan_id
 JOIN manufacturing_planiteration h ON p.head_id=h.id WHERE i.id=NEW.iteration_id AND h.number>=i.number
 ) OR EXISTS(SELECT 1 FROM manufacturing_planreview WHERE iteration_id=NEW.iteration_id) THEN
 RAISE EXCEPTION 'manufacturing references already sealed or invalid' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_reference_guard BEFORE INSERT ON manufacturing_planreference FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_reference_guard();
CREATE FUNCTION rt_manufacturing_head_order() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.head_id IS DISTINCT FROM OLD.head_id AND OLD.head_id IS NOT NULL AND (
 SELECT number FROM manufacturing_planiteration WHERE id=NEW.head_id
 ) <= (SELECT number FROM manufacturing_planiteration WHERE id=OLD.head_id) THEN
 RAISE EXCEPTION 'manufacturing head cannot move backwards' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_head_order BEFORE UPDATE ON manufacturing_plan FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_head_order();
CREATE FUNCTION rt_manufacturing_iteration_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM manufacturing_plan p JOIN engineering_bom b ON b.item_id=p.item_id
 JOIN engineering_bomrevision r ON r.bom_id=b.id JOIN engineering_bomiteration i ON i.revision_id=r.id
 WHERE p.id=NEW.plan_id AND i.id=NEW.source_bom_id AND NEW.content->>'source_bom_id'=i.id::text
 AND NEW.content->'sample_rules'='true'::jsonb) THEN
 RAISE EXCEPTION 'manufacturing iteration must bind product EBOM' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER manufacturing_iteration_guard BEFORE INSERT ON manufacturing_planiteration FOR EACH ROW EXECUTE FUNCTION rt_manufacturing_iteration_guard();
'''

class Migration(migrations.Migration):
    dependencies = [('manufacturing','0004_planreference')]
    operations = [migrations.RunSQL(SQL)]
