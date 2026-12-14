-- Record names saved with list codes are rebuilt with the words.

-- Planning record names stored before the change read "CROP_MAIZE SEASON_MEHER 1.5".
-- This rewrites them to the words the code now gives new records
-- (register_domain/services/plain_text.py, planning_record_name): the crop, the
-- season with the year of the planned date, then the planned area in hectares.
-- Only a name that still starts with its stored code is rewritten, so a second
-- run changes nothing. The intake form table keeps its application reference.
CREATE OR REPLACE FUNCTION pg_temp.list_code_words(code text, prefixes text[]) RETURNS text AS $$
DECLARE
    t text := btrim(coalesce(code, ''));
    prefix text;
    words text;
BEGIN
    IF t !~ '^[A-Z0-9]+(_[A-Z0-9]+)+$' THEN
        RETURN t;
    END IF;
    FOREACH prefix IN ARRAY prefixes LOOP
        IF left(t, length(prefix)) = prefix AND length(t) > length(prefix) THEN
            t := substr(t, length(prefix) + 1);
            EXIT;
        END IF;
    END LOOP;
    words := lower(replace(t, '_', ' '));
    RETURN upper(left(words, 1)) || substr(words, 2);
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION pg_temp.planning_name(commodity text, season text, planned_date date, planned_area numeric) RETURNS text AS $$
DECLARE
    crop text := CASE btrim(coalesce(commodity, ''))
        WHEN 'CROP_MARJORAM_OREGANO' THEN 'Marjoram / oregano'
        WHEN 'CROP_LEMON_SCENTED_EUCALYPTUS' THEN 'Lemon-scented eucalyptus'
        ELSE pg_temp.list_code_words(commodity, ARRAY['CROP_']) END;
    season_words text := pg_temp.list_code_words(season, ARRAY['CROP_SEASON_', 'SEASON_']);
    area text := CASE WHEN planned_area IS NULL THEN '' ELSE trim_scale(planned_area)::text || ' hectares' END;
BEGIN
    IF season_words <> '' AND planned_date IS NOT NULL THEN
        season_words := season_words || ' ' || to_char(planned_date, 'YYYY');
    END IF;
    RETURN concat_ws(', ', NULLIF(crop, ''), NULLIF(season_words, ''), NULLIF(area, ''));
END;
$$ LANGUAGE plpgsql IMMUTABLE;

DO $$
DECLARE
    tbl text;
    required text[] := ARRAY['record_name', 'commodity', 'season', 'planned_date', 'planned_area'];
    built text;
    has_reference boolean;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['g2p_register_plannings', 'g2p_register_history_plannings', 'g2p_intake_form_plannings'] LOOP
        CONTINUE WHEN to_regclass(format('public.%I', tbl)) IS NULL;
        CONTINUE WHEN (SELECT count(*) FROM information_schema.columns c
                       WHERE c.table_schema = 'public' AND c.table_name = tbl AND c.column_name = ANY (required)) <> 5;
        has_reference := EXISTS (SELECT 1 FROM information_schema.columns c
                                 WHERE c.table_schema = 'public' AND c.table_name = tbl
                                   AND c.column_name = 'application_reference');
        -- The exact name the old builder stored: the non-empty commodity, season and
        -- planned area (0 counted as empty), joined by single spaces; on the intake
        -- table the application reference follows unless the name already holds it.
        -- A name that differs in any way is left alone: a person's edit, a name whose
        -- area changed since, a name with lead words from "extra" ("Plot 4 CROP_TEFF
        -- ..."), and a name that is already words.
        built := 'concat_ws('' '', nullif(btrim(commodity), ''''), nullif(btrim(season), ''''), nullif(planned_area, 0)::text)';
        IF has_reference THEN
            built := 'CASE WHEN coalesce(application_reference, '''') <> '''' AND position(application_reference IN ' || built || ') = 0'
                     || ' THEN concat_ws('' '', nullif(' || built || ', ''''), application_reference) ELSE ' || built || ' END';
        END IF;
        EXECUTE format(
            'UPDATE public.%1$I SET record_name = pg_temp.planning_name(commodity, season, planned_date, planned_area)%2$s'
            ' WHERE record_name = %3$s'
            ' AND concat_ws('' '', nullif(btrim(commodity), ''''), nullif(btrim(season), ''''))'
            '     ~ ''^(CROP_[A-Z0-9_]+( (CROP_)?SEASON_[A-Z0-9_]+)?|(CROP_)?SEASON_[A-Z0-9_]+)$''',
            tbl,
            CASE WHEN has_reference
                 THEN ' || CASE WHEN coalesce(application_reference, '''') = '''' THEN '''' ELSE '' '' || application_reference END'
                 ELSE '' END,
            built);
    END LOOP;
END;
$$;
