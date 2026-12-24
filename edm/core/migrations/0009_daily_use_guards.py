from django.db import migrations

SQL=r'''
CREATE TRIGGER immutable_drawing_comment BEFORE UPDATE OR DELETE ON core_drawingcomment
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
CREATE TRIGGER immutable_drawing_comment_event BEFORE UPDATE OR DELETE ON core_drawingcommentevent
 FOR EACH ROW EXECUTE FUNCTION rt_append_only();
ALTER TABLE core_drawingcomment ADD CONSTRAINT drawing_comment_coordinates
 CHECK (page>=1 AND page<=2000 AND x>=0 AND x<=1 AND y>=0 AND y<=1);
ALTER TABLE core_drawingcommentevent ADD CONSTRAINT drawing_comment_action
 CHECK (action IN ('REPLY','RESOLVE','REOPEN'));
CREATE FUNCTION rt_comment_source() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM core_attachment a JOIN core_blob b ON a.blob_id=b.id
  WHERE a.id=NEW.attachment_id AND b.sha256=NEW.source_hash) THEN
  RAISE EXCEPTION 'drawing comment source mismatch' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER comment_source BEFORE INSERT ON core_drawingcomment
 FOR EACH ROW EXECUTE FUNCTION rt_comment_source();
'''

class Migration(migrations.Migration):
    dependencies=[('core','0008_daily_use')]
    operations=[migrations.RunSQL(SQL,migrations.RunSQL.noop)]
