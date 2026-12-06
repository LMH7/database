-- Run after migrations. PostgreSQL 17. Replace the example parameter values.
-- 1. Village group details; grouping identities in a subquery prevents row multiplication.
SELECT p.name,p.sex,p.birth_date,h.code AS household,vg.name AS village_group,ha.name AS hamlet,
       (SELECT string_agg(t.name,', ' ORDER BY t.name) FROM village_person_tags pt JOIN village_tag t ON t.id=pt.tag_id
        WHERE pt.person_id=p.id AND t.deleted_at IS NULL) AS labels
FROM village_person p JOIN village_household h ON h.id=p.household_id
JOIN village_villagergroup vg ON vg.id=h.group_id JOIN village_hamlet ha ON ha.id=vg.hamlet_id
WHERE p.deleted_at IS NULL AND h.deleted_at IS NULL AND vg.id=1 ORDER BY p.name;

-- 2. A person's household, projects, business and attached inspection/record material.
SELECT p.id,p.name,h.code,h.address FROM village_person p JOIN village_household h ON h.id=p.household_id WHERE p.id=1;
SELECT member.name,member.relation FROM village_person target JOIN village_person member ON target.household_id=member.household_id WHERE target.id=1 AND member.deleted_at IS NULL;
SELECT pr.name,pr.progress FROM village_project pr JOIN village_project_people link ON pr.id=link.project_id WHERE link.person_id=1 AND pr.deleted_at IS NULL;
SELECT b.date,b.category,b.description FROM village_business b WHERE b.person_id=1 AND b.deleted_at IS NULL ORDER BY b.date DESC;
SELECT a.* FROM village_attachment a WHERE a.deleted_at IS NULL AND
 ((a.model='person' AND a.object_id=1) OR (a.model='business' AND a.object_id IN (SELECT id FROM village_business WHERE person_id=1)));

-- 3. Gender and exact birthday-based age groups, no stored age.
SELECT * FROM v_population;

-- 4. Hamlet households/population/key residents: aggregate separately to avoid duplicate counts.
WITH hs AS (
 SELECT vg.hamlet_id,count(*) AS households FROM village_household h JOIN village_villagergroup vg ON vg.id=h.group_id WHERE h.deleted_at IS NULL GROUP BY vg.hamlet_id
), ps AS (
 SELECT vg.hamlet_id,count(DISTINCT p.id) AS people,
 count(DISTINCT p.id) FILTER(WHERE EXISTS(SELECT 1 FROM village_person_tags pt JOIN village_tag t ON t.id=pt.tag_id WHERE pt.person_id=p.id AND t.welfare AND t.deleted_at IS NULL)) AS key_people
 FROM village_person p JOIN village_household h ON h.id=p.household_id JOIN village_villagergroup vg ON vg.id=h.group_id
 WHERE p.deleted_at IS NULL AND p.status='normal' AND h.deleted_at IS NULL GROUP BY vg.hamlet_id
)
SELECT ha.name,coalesce(hs.households,0),coalesce(ps.people,0),coalesce(ps.key_people,0)
FROM village_hamlet ha LEFT JOIN hs ON hs.hamlet_id=ha.id LEFT JOIN ps ON ps.hamlet_id=ha.id;

-- 5. Annual lifecycle events: population movement effective dates, not record creation dates.
SELECT kind,count(*) AS events FROM village_populationevent WHERE deleted_at IS NULL
AND date>=date_trunc('year',CURRENT_DATE)::date AND date<(date_trunc('year',CURRENT_DATE)+interval '1 year')::date GROUP BY kind;

-- 6. Monthly photographic ledger/attachment uploads.
SELECT date_trunc('month',created_at)::date AS month,category,count(*) FROM village_attachment WHERE deleted_at IS NULL GROUP BY month,category ORDER BY month DESC;

-- 7. Advanced query: key residents without a visit business record in three months.
SELECT DISTINCT p.id,p.name FROM village_person p JOIN village_person_tags pt ON pt.person_id=p.id JOIN village_tag t ON t.id=pt.tag_id
WHERE p.deleted_at IS NULL AND p.status='normal' AND t.welfare AND NOT EXISTS
(SELECT 1 FROM village_business b WHERE b.person_id=p.id AND b.category='重点人员走访' AND b.deleted_at IS NULL AND b.date>=CURRENT_DATE-interval '3 months');

-- 8. Grid population rank.
SELECT g.code,count(p.id) AS people,dense_rank() OVER(ORDER BY count(p.id) DESC) AS rank
FROM village_grid g LEFT JOIN village_household h ON h.grid_id=g.id AND h.deleted_at IS NULL
LEFT JOIN village_person p ON p.household_id=h.id AND p.deleted_at IS NULL AND p.status='normal' GROUP BY g.id;
