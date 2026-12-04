-- Master Data codes: the ETH-OAN pack (openg2p-data PR #94) renamed codes of
-- the lists below to the Gen1 codes (scripts/packs/sources/gen1_alignment/
-- crosswalk.csv). This file moves what Crop Sown already holds to the new codes:
--
-- 1. coded columns of the register, history and intake tables: the crop lists
--    Crop Sown records (crop, category, water source, disease, ownership type
--    (the forms offer LAND_OWNERSHIP_TYPE there, so its CROP_SHARE moves too),
--    and cultivation_type, which ODK fills from FARM_MACHINERY), and the copy
--    of the farmer's details it keeps (farmers.*, crop_sowns.farmer_*);
-- 2. change request payloads, so a request made before and approved after the
--    move writes the new codes too;
-- 3. display text: every translation keyed by an old code is copied to its new
--    code, in every language, unless the new key has text already.
--
-- The moves are the pack's renames plus, where the pack keeps an old code next
-- to its Gen1 one (LANGUAGE, SOURCE_OF_INCOME), the same move the
-- Farmer registry makes (farmer-registry register_domain/codelists.py RENAMED), so a code
-- copied from the Farmer registry and one entered here are the same code.
-- Same method as farmer-registry meta_data/site-configuration/87_zz_codelist_codes.sql.
-- Only an old code is ever rewritten, so a replay changes nothing; the seed
-- runs this file on every deploy. A table or column that does not exist is
-- skipped.

CREATE TEMP TABLE codelist_renamed (list_id text, old_code text, new_code text, PRIMARY KEY (list_id, old_code));
INSERT INTO codelist_renamed (list_id, old_code, new_code) VALUES
  ('CROP_CATEGORY', 'CROPCAT_CEREAL', 'cereals'),
  ('CROP_CATEGORY', 'CROPCAT_OILSEED', 'oil_seeds'),
  ('CROP_COMMODITY', 'CROP_MAIZE', 'maize'),
  ('CROP_COMMODITY', 'CROP_TEFF', 'teff'),
  ('CROP_COMMODITY', 'CROP_MALT_BARLEY', 'malt_barley'),
  ('CROP_COMMODITY', 'CROP_BARLEY', 'food_barley'),
  ('CROP_COMMODITY', 'CROP_SORGHUM', 'sorghum'),
  ('CROP_COMMODITY', 'CROP_RICE', 'rice'),
  ('CROP_COMMODITY', 'CROP_FINGER_MILLET', 'finger_millet'),
  ('CROP_COMMODITY', 'CROP_FABA_BEAN', 'faba_bean'),
  ('CROP_COMMODITY', 'CROP_FIELD_PEA', 'field_pea'),
  ('CROP_COMMODITY', 'CROP_HARICOT_BEAN', 'haricot_bean'),
  ('CROP_COMMODITY', 'CROP_SOYBEAN', 'soybean'),
  ('CROP_COMMODITY', 'CROP_CHICKPEA', 'chickpea'),
  ('CROP_COMMODITY', 'CROP_LENTIL', 'lentil'),
  ('CROP_COMMODITY', 'CROP_NOUG', 'nug'),
  ('CROP_COMMODITY', 'CROP_SESAME', 'sesame'),
  ('CROP_COMMODITY', 'CROP_AVOCADO', 'avocado'),
  ('CROP_COMMODITY', 'CROP_BANANA', 'banana'),
  ('CROP_COMMODITY', 'CROP_MANGO', 'mango'),
  ('CROP_COMMODITY', 'CROP_PAPAYA', 'papaya'),
  ('CROP_COMMODITY', 'CROP_PINEAPPLE', 'pineapple'),
  ('CROP_COMMODITY', 'CROP_TOMATO', 'tomato'),
  ('CROP_COMMODITY', 'CROP_ONION', 'onion'),
  ('CROP_COMMODITY', 'CROP_CABBAGE', 'cabbage'),
  ('CROP_COMMODITY', 'CROP_CARROT', 'carrot'),
  ('CROP_COMMODITY', 'CROP_GARLIC', 'garlic'),
  ('CROP_COMMODITY', 'CROP_SHALLOT', 'shallot'),
  ('CROP_COMMODITY', 'CROP_PEPPER', 'pepper'),
  ('CROP_COMMODITY', 'CROP_POTATO', 'potato'),
  ('CROP_COMMODITY', 'CROP_SWEET_POTATO', 'sweet_potato'),
  ('CROP_COMMODITY', 'CROP_ENSET', 'enset'),
  ('CROP_COMMODITY', 'CROP_TARO', 'taro'),
  ('CROP_COMMODITY', 'CROP_YAM', 'yam'),
  ('CROP_COMMODITY', 'CROP_CASSAVA', 'cassava'),
  ('CROP_COMMODITY', 'CROP_COFFEE', 'coffee'),
  ('CROP_COMMODITY', 'CROP_GINGER', 'ginger'),
  ('CROP_COMMODITY', 'CROP_TURMERIC', 'turmeric'),
  ('CROP_COMMODITY', 'CROP_CARDAMOM', 'cardamom'),
  ('CROP_COMMODITY', 'CROP_FENUGREEK', 'fenugreek'),
  ('CROP_COMMODITY', 'CROP_BLACK_PEPPER', 'black_pepper'),
  ('CROP_COMMODITY', 'CROP_SUNFLOWER', 'sunflower'),
  ('CROP_COMMODITY', 'CROP_KORARIMA', 'korerima'),
  ('CROP_DISEASE', 'ANTHRACNOSE', 'anthracnose'),
  ('CROP_DISEASE', 'RUST', 'rust'),
  ('CROP_DISEASE', 'POWDERY_MILDEW', 'powdery_mildew'),
  ('CROP_DISEASE', 'ROOT_ROT', 'root_rot'),
  ('CROP_DISEASE', 'WILT', 'wilt'),
  ('CROP_DISEASE', 'DOWNY_MILDEW', 'downy_mildew'),
  ('EDUCATION_LEVEL', 'ILLITERATE', 'illiterate'),
  ('EDUCATION_LEVEL', 'CAN_READ_AND_WRITE', 'read_write'),
  ('EDUCATION_LEVEL', 'BASIC', 'basic'),
  ('EDUCATION_LEVEL', 'INTERMEDIARY', 'intermediary'),
  ('EDUCATION_LEVEL', 'HIGHER_EDUCATION', 'higher_education'),
  ('FARMING_TYPE', 'CROP', 'crop_farming'),
  ('FARMING_TYPE', 'LIVESTOCK', 'livestock_farming'),
  ('FARMING_TYPE', 'MIXED', 'mixed_farming'),
  ('FARM_MACHINERY', 'MACH_TRACTOR', 'tractor'),
  ('FARM_MACHINERY', 'MACH_COMBINE', 'combine_harvester'),
  ('FARM_MACHINERY', 'MACH_ROW_PLANTER', 'planter'),
  ('FARM_MACHINERY', 'MACH_THRESHER', 'multi_crop_trasher'),
  ('GENDER', 'MALE', 'Male'),
  ('GENDER', 'FEMALE', 'Female'),
  ('LANGUAGE', 'AMHARIC', 'Amharic'),
  ('LANGUAGE', 'AFAAN_OROMO', 'Afaan Oromoo'),
  ('LANGUAGE', 'TIGRINYA', 'Tigrinya'),
  ('LANGUAGE', 'AFAR', 'Afar'),
  ('LANGUAGE', 'SOMALI', 'Somali'),
  ('LANGUAGE', 'WOLAYTTA', 'Wolaytta'),
  ('LANGUAGE', 'GEDEO', 'Gedeo'),
  ('LANGUAGE', 'GAMO', 'Gamo'),
  ('LANGUAGE', 'SILTE', 'Silte'),
  ('LANGUAGE', 'SIDAAMU_AFOO', 'Sidamo'),
  ('LANGUAGE', 'GURAGIGNA', 'Gurage'),
  ('LANGUAGE', 'HADIYYISA', 'Hadiyya'),
  ('LANGUAGE', 'KAFI_NOONOO', 'Kafa'),
  ('LANGUAGE', 'OTHER', 'Other'),
  ('MARITAL_STATUS', 'SINGLE', 'single'),
  ('MARITAL_STATUS', 'MARRIED', 'married'),
  ('MARITAL_STATUS', 'DIVORCED', 'divorced'),
  ('MARITAL_STATUS', 'WIDOWED', 'widowed'),
  ('OWNERSHIP_TYPE', 'OWNER', 'owner'),
  ('OWNERSHIP_TYPE', 'TENANT', 'tenant'),
  ('OWNERSHIP_TYPE', 'CROP_SHARING', 'crop_share'),
  ('OWNERSHIP_TYPE', 'CROP_SHARE', 'crop_share'),
  ('OWNERSHIP_TYPE', 'FAMILY_GIFT', 'family_gift'),
  ('SOURCE_OF_INCOME', 'SOI_CROP_PRODUCTION', 'crop'),
  ('SOURCE_OF_INCOME', 'SOI_LIVESTOCK_PRODUCTION', 'livestock'),
  ('SOURCE_OF_INCOME', 'SOI_GOVERNMENT_NGO_SUPPORT', 'gov_ngo'),
  ('SOURCE_OF_INCOME', 'SOI_OTHERS', 'other'),
  ('WATER_SOURCE', 'WS_RAINFED', 'rainfall'),
  ('WATER_SOURCE', 'WS_WATER_HARVESTING', 'water_harvesting'),
  ('WATER_SOURCE', 'WS_SURFACE_WATER', 'surface_water'),
  ('WATER_SOURCE', 'WS_IRRIGATION_GROUND', 'irrigation_ground'),
  ('WATER_SOURCE', 'WS_IRRIGATION_SURFACE', 'irrigation_surface'),
  ('WATER_SOURCE', 'WS_WELL_GROUND', 'well_water')
ON CONFLICT DO NOTHING;

CREATE TEMP TABLE codelist_stored (column_name text, list_id text, register text, PRIMARY KEY (column_name, register));
INSERT INTO codelist_stored (column_name, list_id, register) VALUES
  ('commodity', 'CROP_COMMODITY', 'harvests'),
  ('commodity', 'CROP_COMMODITY', 'sowings'),
  ('commodity', 'CROP_COMMODITY', 'plannings'),
  ('commodity', 'CROP_COMMODITY', 'cultivations'),
  ('commodity', 'CROP_COMMODITY', 'infestations'),
  ('commodity', 'CROP_COMMODITY', 'productions'),
  ('primary_commodity', 'CROP_COMMODITY', 'clusters'),
  ('primary_commodity', 'CROP_COMMODITY', 'cultivation_clusters'),
  ('secondary_commodity', 'CROP_COMMODITY', 'clusters'),
  ('secondary_commodity', 'CROP_COMMODITY', 'cultivation_clusters'),
  ('crop_category', 'CROP_CATEGORY', 'plannings'),
  ('crop_category', 'CROP_CATEGORY', 'cultivations'),
  ('crop_category', 'CROP_CATEGORY', 'productions'),
  ('water_source', 'WATER_SOURCE', 'clusters'),
  ('water_source', 'WATER_SOURCE', 'cultivation_clusters'),
  ('water_source', 'WATER_SOURCE', 'plannings'),
  ('water_source', 'WATER_SOURCE', 'cultivations'),
  ('disease_type', 'CROP_DISEASE', 'infestations'),
  ('ownership_type', 'OWNERSHIP_TYPE', 'harvests'),
  ('ownership_type', 'OWNERSHIP_TYPE', 'sowings'),
  ('ownership_type', 'OWNERSHIP_TYPE', 'plannings'),
  ('ownership_type', 'OWNERSHIP_TYPE', 'cultivations'),
  ('cultivation_type', 'FARM_MACHINERY', 'cultivations'),
  ('gender', 'GENDER', 'farmers'),
  ('language_spoken', 'LANGUAGE', 'farmers'),
  ('marital_status', 'MARITAL_STATUS', 'farmers'),
  ('education_level', 'EDUCATION_LEVEL', 'farmers'),
  ('source_of_income', 'SOURCE_OF_INCOME', 'farmers'),
  ('farming_type', 'FARMING_TYPE', 'farmers'),
  ('farmer_gender', 'GENDER', 'crop_sowns'),
  ('farmer_marital_status', 'MARITAL_STATUS', 'crop_sowns'),
  ('farmer_education_level', 'EDUCATION_LEVEL', 'crop_sowns'),
  ('farmer_language_spoken', 'LANGUAGE', 'crop_sowns')
ON CONFLICT DO NOTHING;

CREATE TEMP TABLE codelist_labels (old_code text, new_code text, PRIMARY KEY (old_code, new_code));
INSERT INTO codelist_labels (old_code, new_code) VALUES
  ('AFAAN_OROMO', 'Afaan Oromoo'),
  ('AFAR', 'Afar'),
  ('AMHARIC', 'Amharic'),
  ('ANTHRACNOSE', 'anthracnose'),
  ('BASIC', 'basic'),
  ('CAN_READ_AND_WRITE', 'read_write'),
  ('CROP', 'crop_farming'),
  ('CROPCAT_CEREAL', 'cereals'),
  ('CROPCAT_OILSEED', 'oil_seeds'),
  ('CROP_AVOCADO', 'avocado'),
  ('CROP_BANANA', 'banana'),
  ('CROP_BARLEY', 'food_barley'),
  ('CROP_BLACK_PEPPER', 'black_pepper'),
  ('CROP_CABBAGE', 'cabbage'),
  ('CROP_CARDAMOM', 'cardamom'),
  ('CROP_CARROT', 'carrot'),
  ('CROP_CASSAVA', 'cassava'),
  ('CROP_CHICKPEA', 'chickpea'),
  ('CROP_COFFEE', 'coffee'),
  ('CROP_ENSET', 'enset'),
  ('CROP_FABA_BEAN', 'faba_bean'),
  ('CROP_FENUGREEK', 'fenugreek'),
  ('CROP_FIELD_PEA', 'field_pea'),
  ('CROP_FINGER_MILLET', 'finger_millet'),
  ('CROP_GARLIC', 'garlic'),
  ('CROP_GINGER', 'ginger'),
  ('CROP_HARICOT_BEAN', 'haricot_bean'),
  ('CROP_KORARIMA', 'korerima'),
  ('CROP_LENTIL', 'lentil'),
  ('CROP_MAIZE', 'maize'),
  ('CROP_MALT_BARLEY', 'malt_barley'),
  ('CROP_MANGO', 'mango'),
  ('CROP_NOUG', 'nug'),
  ('CROP_ONION', 'onion'),
  ('CROP_PAPAYA', 'papaya'),
  ('CROP_PEPPER', 'pepper'),
  ('CROP_PINEAPPLE', 'pineapple'),
  ('CROP_POTATO', 'potato'),
  ('CROP_RICE', 'rice'),
  ('CROP_SESAME', 'sesame'),
  ('CROP_SHALLOT', 'shallot'),
  ('CROP_SHARE', 'crop_share'),
  ('CROP_SHARING', 'crop_share'),
  ('CROP_SORGHUM', 'sorghum'),
  ('CROP_SOYBEAN', 'soybean'),
  ('CROP_SUNFLOWER', 'sunflower'),
  ('CROP_SWEET_POTATO', 'sweet_potato'),
  ('CROP_TARO', 'taro'),
  ('CROP_TEFF', 'teff'),
  ('CROP_TOMATO', 'tomato'),
  ('CROP_TURMERIC', 'turmeric'),
  ('CROP_YAM', 'yam'),
  ('DIVORCED', 'divorced'),
  ('DOWNY_MILDEW', 'downy_mildew'),
  ('FAMILY_GIFT', 'family_gift'),
  ('FEMALE', 'Female'),
  ('GAMO', 'Gamo'),
  ('GEDEO', 'Gedeo'),
  ('GURAGIGNA', 'Gurage'),
  ('HADIYYISA', 'Hadiyya'),
  ('HIGHER_EDUCATION', 'higher_education'),
  ('ILLITERATE', 'illiterate'),
  ('INTERMEDIARY', 'intermediary'),
  ('KAFI_NOONOO', 'Kafa'),
  ('LIVESTOCK', 'livestock_farming'),
  ('MACH_COMBINE', 'combine_harvester'),
  ('MACH_ROW_PLANTER', 'planter'),
  ('MACH_THRESHER', 'multi_crop_trasher'),
  ('MACH_TRACTOR', 'tractor'),
  ('MALE', 'Male'),
  ('MARRIED', 'married'),
  ('MIXED', 'mixed_farming'),
  ('OTHER', 'Other'),
  ('OWNER', 'owner'),
  ('POWDERY_MILDEW', 'powdery_mildew'),
  ('ROOT_ROT', 'root_rot'),
  ('RUST', 'rust'),
  ('SIDAAMU_AFOO', 'Sidamo'),
  ('SILTE', 'Silte'),
  ('SINGLE', 'single'),
  ('SOI_CROP_PRODUCTION', 'crop'),
  ('SOI_GOVERNMENT_NGO_SUPPORT', 'gov_ngo'),
  ('SOI_LIVESTOCK_PRODUCTION', 'livestock'),
  ('SOI_OTHERS', 'other'),
  ('SOMALI', 'Somali'),
  ('TENANT', 'tenant'),
  ('TIGRINYA', 'Tigrinya'),
  ('WIDOWED', 'widowed'),
  ('WILT', 'wilt'),
  ('WOLAYTTA', 'Wolaytta'),
  ('WS_IRRIGATION_GROUND', 'irrigation_ground'),
  ('WS_IRRIGATION_SURFACE', 'irrigation_surface'),
  ('WS_RAINFED', 'rainfall'),
  ('WS_SURFACE_WATER', 'surface_water'),
  ('WS_WATER_HARVESTING', 'water_harvesting'),
  ('WS_WELL_GROUND', 'well_water')
ON CONFLICT DO NOTHING;

-- 1. Stored rows.
DO $codelist_rows$
DECLARE
  stored record;
  prefix text;
  target text;
  kind text;
  moved bigint;
BEGIN
  FOR stored IN SELECT * FROM codelist_stored LOOP
    FOREACH prefix IN ARRAY ARRAY['g2p_register_', 'g2p_register_history_', 'g2p_intake_form_'] LOOP
      target := prefix || stored.register;
      SELECT data_type INTO kind FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = target AND column_name = stored.column_name;
      CONTINUE WHEN kind IS NULL;
      IF kind IN ('json', 'jsonb') THEN
        EXECUTE format(
          'UPDATE public.%1$I SET %2$I = (
             SELECT json_agg(COALESCE(r.new_code, a.code) ORDER BY a.n)
               FROM json_array_elements_text(%2$I::json) WITH ORDINALITY AS a(code, n)
               LEFT JOIN codelist_renamed r ON r.list_id = $1 AND r.old_code = a.code)::%3$s
           WHERE json_typeof(%2$I::json) = ''array''
             AND EXISTS (SELECT 1 FROM json_array_elements_text(%2$I::json) AS e(code)
                         JOIN codelist_renamed r ON r.list_id = $1 AND r.old_code = e.code)',
          target, stored.column_name, kind) USING stored.list_id;
        GET DIAGNOSTICS moved = ROW_COUNT;
        IF moved > 0 THEN
          RAISE NOTICE 'Master Data codes: % rows of %.% moved to the new codes', moved, target, stored.column_name;
        END IF;
        -- A json column can also hold one code as a plain JSON string (rows written
        -- before the column became a list): recode that shape too.
        EXECUTE format(
          'UPDATE public.%1$I t SET %2$I = to_json(r.new_code::text)::%3$s FROM codelist_renamed r
            WHERE r.list_id = $1 AND json_typeof(t.%2$I::json) = ''string'' AND t.%2$I::json #>> ''{}'' = r.old_code',
          target, stored.column_name, kind) USING stored.list_id;
      ELSE
        EXECUTE format(
          'UPDATE public.%1$I t SET %2$I = r.new_code FROM codelist_renamed r
            WHERE r.list_id = $1 AND t.%2$I = r.old_code',
          target, stored.column_name) USING stored.list_id;
      END IF;
      GET DIAGNOSTICS moved = ROW_COUNT;
      IF moved > 0 THEN
        RAISE NOTICE 'Master Data codes: % rows of %.% moved to the new codes', moved, target, stored.column_name;
      END IF;
    END LOOP;
  END LOOP;
END $codelist_rows$;

-- 2. Change request payloads: a coded field is recoded wherever it sits.
CREATE FUNCTION pg_temp.codelist_recode(payload jsonb) RETURNS jsonb LANGUAGE plpgsql AS $codelist_recode$
DECLARE
  result jsonb;
BEGIN
  IF jsonb_typeof(payload) = 'array' THEN
    SELECT COALESCE(jsonb_agg(pg_temp.codelist_recode(e) ORDER BY n), '[]'::jsonb) INTO result
      FROM jsonb_array_elements(payload) WITH ORDINALITY AS a(e, n);
    RETURN result;
  END IF;
  IF jsonb_typeof(payload) IS DISTINCT FROM 'object' THEN
    RETURN payload;
  END IF;
  SELECT COALESCE(jsonb_object_agg(kv.key, CASE
           WHEN s.list_id IS NULL THEN pg_temp.codelist_recode(kv.value)
           WHEN jsonb_typeof(kv.value) = 'string' THEN to_jsonb(COALESCE(
             (SELECT r.new_code FROM codelist_renamed r WHERE r.list_id = s.list_id AND r.old_code = kv.value #>> '{}'),
             kv.value #>> '{}'))
           WHEN jsonb_typeof(kv.value) = 'array' THEN (
             SELECT COALESCE(jsonb_agg(CASE WHEN jsonb_typeof(e) = 'string' THEN to_jsonb(COALESCE(
                      (SELECT r.new_code FROM codelist_renamed r WHERE r.list_id = s.list_id AND r.old_code = e #>> '{}'),
                      e #>> '{}')) ELSE e END ORDER BY n), '[]'::jsonb)
               FROM jsonb_array_elements(kv.value) WITH ORDINALITY AS a(e, n))
           ELSE kv.value END), '{}'::jsonb) INTO result
    FROM jsonb_each(payload) AS kv
    LEFT JOIN (SELECT DISTINCT column_name, list_id FROM codelist_stored) s ON s.column_name = kv.key;
  RETURN result;
END $codelist_recode$;

DO $codelist_payloads$
DECLARE
  moved bigint;
BEGIN
  IF to_regclass('public.g2p_register_change_request_payloads') IS NULL THEN
    RETURN;
  END IF;
  UPDATE public.g2p_register_change_request_payloads
     SET change_payload = pg_temp.codelist_recode(change_payload::jsonb)::json
   WHERE change_payload IS NOT NULL
     AND change_payload::jsonb IS DISTINCT FROM pg_temp.codelist_recode(change_payload::jsonb);
  GET DIAGNOSTICS moved = ROW_COUNT;
  IF moved > 0 THEN
    RAISE NOTICE 'Master Data codes: % change request payloads moved to the new codes', moved;
  END IF;
END $codelist_payloads$;

-- 3. Display text for the new codes.
UPDATE "public"."registry_languages" l
   SET "domain_translation" = (l."domain_translation"::jsonb || add.text)::json
  FROM (SELECT g."language_id", jsonb_object_agg(c.new_code, g."domain_translation"::jsonb -> c.old_code) AS text
          FROM "public"."registry_languages" g
          JOIN codelist_labels c ON g."domain_translation"::jsonb ? c.old_code
                                AND NOT g."domain_translation"::jsonb ? c.new_code
         GROUP BY g."language_id") add
 WHERE l."language_id" = add."language_id";

UPDATE "public"."registry_languages" l
   SET "core_translation" = (l."core_translation"::jsonb || add.text)::json
  FROM (SELECT g."language_id", jsonb_object_agg(c.new_code, g."core_translation"::jsonb -> c.old_code) AS text
          FROM "public"."registry_languages" g
          JOIN codelist_labels c ON g."core_translation"::jsonb ? c.old_code
                                AND NOT g."core_translation"::jsonb ? c.new_code
         GROUP BY g."language_id") add
 WHERE l."language_id" = add."language_id";

DROP FUNCTION pg_temp.codelist_recode(jsonb);
DROP TABLE codelist_renamed, codelist_stored, codelist_labels;
