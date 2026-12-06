from pathlib import Path
from django.db import migrations

def install(apps,schema_editor):
    if schema_editor.connection.vendor=='postgresql':
        sql=(Path(__file__).resolve().parents[2]/'sql/02_integrity_views.sql').read_text(encoding='utf-8')
        schema_editor.execute(sql,params=None)
    else:
        schema_editor.execute('''CREATE VIEW v_person_summary AS SELECT p.id,p.name,p.sex,p.birth_date,p.status,h.code AS household_code,h.grid_id,h.group_id,h.drum,g.hamlet_id FROM village_person p JOIN village_household h ON h.id=p.household_id JOIN village_villagergroup g ON g.id=h.group_id WHERE p.deleted_at IS NULL AND h.deleted_at IS NULL''')

class Migration(migrations.Migration):
    dependencies=[('village','0001_initial')]
    operations=[migrations.RunPython(install)]
