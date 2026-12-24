from django.db import migrations

SQL=r'''
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['itemiteration','bomiteration','bomline','itemdocumentlink','engineeringsnapshot','frozenmember','changedocument','engineeringdecision','engineeringrelease','dependencymanifest','dependencyvalidation','exchangebatch'] LOOP
 EXECUTE format('CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON engineering_%s FOR EACH ROW EXECUTE FUNCTION rt_append_only()',t);
 END LOOP;
END $$;
CREATE FUNCTION rt_engineering_collection() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE frozen boolean;
BEGIN
 IF TG_TABLE_NAME='engineering_bomline' THEN
  SELECT EXISTS(SELECT 1 FROM engineering_bomrevision WHERE head_id=NEW.iteration_id) OR
         EXISTS(SELECT 1 FROM engineering_frozenmember WHERE bom_iteration_id=NEW.iteration_id) INTO frozen;
 ELSE
  SELECT EXISTS(SELECT 1 FROM engineering_itemrevision WHERE head_id=NEW.iteration_id) OR
         EXISTS(SELECT 1 FROM engineering_frozenmember WHERE item_iteration_id=NEW.iteration_id) INTO frozen;
 END IF;
 IF frozen THEN RAISE EXCEPTION 'engineering content collection is sealed' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER sealed_collection BEFORE INSERT ON engineering_bomline FOR EACH ROW EXECUTE FUNCTION rt_engineering_collection();
CREATE TRIGGER sealed_collection BEFORE INSERT ON engineering_itemdocumentlink FOR EACH ROW EXECUTE FUNCTION rt_engineering_collection();
CREATE FUNCTION rt_engineering_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.number<>NEW.number OR OLD.label<>NEW.label THEN RAISE EXCEPTION 'permanent revision identity' USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='engineering_itemrevision' THEN
  IF OLD.item_id<>NEW.item_id OR OLD.configuration<>NEW.configuration THEN RAISE EXCEPTION 'permanent item revision' USING ERRCODE='23514'; END IF;
  IF NEW.head_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM engineering_itemiteration WHERE id=NEW.head_id AND revision_id=NEW.id) THEN RAISE EXCEPTION 'head belongs to another revision' USING ERRCODE='23514'; END IF;
 ELSE
  IF OLD.bom_id<>NEW.bom_id OR OLD.item_revision_id<>NEW.item_revision_id THEN RAISE EXCEPTION 'permanent BOM revision' USING ERRCODE='23514'; END IF;
  IF NEW.head_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM engineering_bomiteration WHERE id=NEW.head_id AND revision_id=NEW.id) THEN RAISE EXCEPTION 'head belongs to another revision' USING ERRCODE='23514'; END IF;
 END IF;
 IF OLD.status<>'DRAFT' AND OLD.head_id IS DISTINCT FROM NEW.head_id THEN RAISE EXCEPTION 'frozen engineering head' USING ERRCODE='23514'; END IF;
 IF OLD.status IN ('RELEASED','SUPERSEDED','VOID') AND NEW.status NOT IN ('RELEASED','SUPERSEDED','VOID') THEN RAISE EXCEPTION 'formal content cannot become draft' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER revision_guard BEFORE UPDATE ON engineering_itemrevision FOR EACH ROW EXECUTE FUNCTION rt_engineering_revision();
CREATE TRIGGER revision_guard BEFORE UPDATE ON engineering_bomrevision FOR EACH ROW EXECUTE FUNCTION rt_engineering_revision();
CREATE FUNCTION rt_engineering_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='engineering_item' THEN
  IF OLD.namespace<>NEW.namespace OR OLD.code<>NEW.code OR OLD.owner_id<>NEW.owner_id OR OLD.scope_id<>NEW.scope_id OR OLD.unit<>NEW.unit OR OLD.kind<>NEW.kind OR OLD.legacy_code<>NEW.legacy_code THEN RAISE EXCEPTION 'permanent item identity' USING ERRCODE='23514'; END IF;
  IF NEW.current_revision_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM engineering_itemrevision WHERE id=NEW.current_revision_id AND item_id=NEW.id AND status='RELEASED') THEN RAISE EXCEPTION 'invalid item baseline' USING ERRCODE='23514'; END IF;
 ELSE
  IF OLD.item_id<>NEW.item_id OR OLD.usage<>NEW.usage OR OLD.configuration<>NEW.configuration THEN RAISE EXCEPTION 'permanent BOM identity' USING ERRCODE='23514'; END IF;
  IF NEW.current_revision_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM engineering_bomrevision WHERE id=NEW.current_revision_id AND bom_id=NEW.id AND status='RELEASED') THEN RAISE EXCEPTION 'invalid BOM baseline' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER identity_guard BEFORE UPDATE ON engineering_item FOR EACH ROW EXECUTE FUNCTION rt_engineering_identity();
CREATE TRIGGER identity_guard BEFORE UPDATE ON engineering_bom FOR EACH ROW EXECUTE FUNCTION rt_engineering_identity();
CREATE FUNCTION rt_change_member() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE cid uuid;
BEGIN
 IF TG_OP='DELETE' THEN cid=OLD.change_id; ELSE cid=NEW.change_id; END IF;
 IF EXISTS(SELECT 1 FROM engineering_changeset WHERE id=cid AND status<>'DRAFT') THEN RAISE EXCEPTION 'change membership is frozen' USING ERRCODE='23514'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
END $$;
CREATE TRIGGER change_member_guard BEFORE INSERT OR UPDATE OR DELETE ON engineering_changemember FOR EACH ROW EXECUTE FUNCTION rt_change_member();
CREATE FUNCTION rt_change_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM engineering_engineeringsnapshot WHERE change_id=OLD.id) AND
 (OLD.title<>NEW.title OR OLD.reason<>NEW.reason OR OLD.test_only<>NEW.test_only OR OLD.created_by_id<>NEW.created_by_id OR OLD.reviewer_id IS DISTINCT FROM NEW.reviewer_id OR OLD.approver_id IS DISTINCT FROM NEW.approver_id) THEN
  RAISE EXCEPTION 'change snapshot identity is frozen' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER change_guard BEFORE UPDATE ON engineering_changeset FOR EACH ROW EXECUTE FUNCTION rt_change_guard();
CREATE FUNCTION rt_dependency_evidence() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE iid uuid;
BEGIN
 IF TG_TABLE_NAME='engineering_dependencymanifest' THEN iid=NEW.iteration_id;
 ELSE SELECT iteration_id INTO iid FROM engineering_dependencymanifest WHERE id=NEW.manifest_id; END IF;
 IF EXISTS(SELECT 1 FROM engineering_frozenmember WHERE item_iteration_id=iid) THEN RAISE EXCEPTION 'dependency evidence is frozen' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER dependency_guard BEFORE INSERT ON engineering_dependencymanifest FOR EACH ROW EXECUTE FUNCTION rt_dependency_evidence();
CREATE TRIGGER dependency_guard BEFORE INSERT ON engineering_dependencyvalidation FOR EACH ROW EXECUTE FUNCTION rt_dependency_evidence();
'''

class Migration(migrations.Migration):
    dependencies=[('engineering','0001_initial'),('core','0002_immutable_guards')]
    # Engineering engineering history is intentionally not destructively downgraded.
    operations=[migrations.RunSQL(SQL)]
