-- PostgreSQL 17; automatically installed by migration 0002.
CREATE OR REPLACE FUNCTION village_valid_identity(idno text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE STRICT AS $$
DECLARE weights int[] := ARRAY[7,9,10,5,8,4,2,1,6,3,7,9,10,5,8,4,2];
        checks text := '10X98765432'; total int := 0; i int; d date;
BEGIN
  IF idno !~ '^[1-9][0-9]{16}[0-9X]$' THEN RETURN false; END IF;
  BEGIN
    d := make_date(substring(idno,7,4)::int,substring(idno,11,2)::int,substring(idno,13,2)::int);
  EXCEPTION WHEN OTHERS THEN RETURN false; END;
  IF extract(year FROM d)<1900 THEN RETURN false; END IF;
  FOR i IN 1..17 LOOP total := total + substring(idno,i,1)::int * weights[i]; END LOOP;
  RETURN substring(checks,total%11+1,1) = right(idno,1);
END $$;
ALTER TABLE village_person ADD CONSTRAINT person_identity_checksum CHECK (village_valid_identity(identity));
ALTER TABLE village_person ADD CONSTRAINT person_birth_matches CHECK (to_char(birth_date,'YYYYMMDD')=substring(identity,7,8) AND birth_date<=CURRENT_DATE);
ALTER TABLE village_person ADD CONSTRAINT person_phone_valid CHECK (phone='' OR phone ~ '^1[3-9][0-9]{9}$');
ALTER TABLE village_household ADD CONSTRAINT household_phone_valid CHECK (contact='' OR contact ~ '^1[3-9][0-9]{9}$');
ALTER TABLE village_person ADD CONSTRAINT disability_details CHECK (health<>'残疾' OR (disability_type<>'' AND disability_level<>''));
ALTER TABLE village_household ADD CONSTRAINT household_drum_valid CHECK (drum IN ('仁','义','礼','智','信'));

CREATE OR REPLACE FUNCTION village_check_household() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE invalid_id bigint;
BEGIN
  SELECT h.id INTO invalid_id FROM village_household h
  LEFT JOIN village_person p ON p.id=h.head_id
  LEFT JOIN village_grid g ON g.id=h.grid_id
  LEFT JOIN village_villagergroup vg ON vg.id=h.group_id
  WHERE h.deleted_at IS NULL AND (p.id IS NULL OR p.household_id<>h.id OR p.deleted_at IS NOT NULL
    OR p.status<>'normal' OR g.deleted_at IS NOT NULL OR vg.deleted_at IS NOT NULL) LIMIT 1;
  IF invalid_id IS NOT NULL THEN RAISE EXCEPTION '有效家庭 % 必须有本户正常成员担任户主，且归属有效组织',invalid_id USING ERRCODE='23514'; END IF;
  IF EXISTS (SELECT 1 FROM village_person p JOIN village_household h ON h.id=p.household_id WHERE p.deleted_at IS NULL AND h.deleted_at IS NOT NULL)
  THEN RAISE EXCEPTION '有效人员不能属于已作废家庭' USING ERRCODE='23514'; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER household_head_at_commit AFTER INSERT OR UPDATE ON village_household
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION village_check_household();
CREATE CONSTRAINT TRIGGER person_household_at_commit AFTER INSERT OR UPDATE ON village_person
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION village_check_household();

CREATE OR REPLACE FUNCTION village_check_party_grid() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS(SELECT 1 FROM village_partyprofile p WHERE p.deleted_at IS NULL AND NOT EXISTS
    (SELECT 1 FROM village_partyassignment a JOIN village_grid g ON g.id=a.grid_id WHERE a.profile_id=p.id AND a.deleted_at IS NULL AND g.deleted_at IS NULL))
  THEN RAISE EXCEPTION '有效党员至少关联一个有效服务网格' USING ERRCODE='23514'; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER party_at_least_one_grid AFTER INSERT OR UPDATE ON village_partyprofile
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION village_check_party_grid();
CREATE CONSTRAINT TRIGGER assignment_at_least_one_grid AFTER INSERT OR UPDATE OR DELETE ON village_partyassignment
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION village_check_party_grid();

CREATE OR REPLACE FUNCTION village_no_physical_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '关键村务记录不得物理删除，请逻辑作废' USING ERRCODE='23514'; END $$;
DO $$ DECLARE t text; BEGIN
FOREACH t IN ARRAY ARRAY['person','household','project','attachment','contract','cashentry','receipt','inspection','hazard','welfarecase','certificate'] LOOP
  EXECUTE format('CREATE TRIGGER preserve_history BEFORE DELETE ON village_%I FOR EACH ROW EXECUTE FUNCTION village_no_physical_delete()',t);
END LOOP; END $$;
CREATE OR REPLACE FUNCTION village_audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '操作日志只允许追加' USING ERRCODE='23514'; END $$;
CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON village_audit FOR EACH ROW EXECUTE FUNCTION village_audit_append_only();

CREATE VIEW v_person_summary AS
SELECT p.id,p.name,p.sex,p.birth_date,p.status,h.code AS household_code,h.grid_id,h.group_id,h.drum,vg.hamlet_id,
       date_part('year',age(CURRENT_DATE,p.birth_date))::int AS age_years
FROM village_person p JOIN village_household h ON h.id=p.household_id
JOIN village_villagergroup vg ON vg.id=h.group_id
WHERE p.deleted_at IS NULL AND h.deleted_at IS NULL;
CREATE VIEW v_population AS SELECT
  count(*) AS total,count(*) FILTER(WHERE sex='M') AS male,count(*) FILTER(WHERE sex='F') AS female,
  count(*) FILTER(WHERE age_years<18) AS under_18,
  count(*) FILTER(WHERE age_years BETWEEN 18 AND 59) AS age_18_59,
  count(*) FILTER(WHERE age_years>=60) AS over_60
FROM v_person_summary WHERE status='normal';
