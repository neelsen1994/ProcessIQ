DO $$
DECLARE
  r RECORD;
  v_exists boolean;
BEGIN
  CREATE TEMP TABLE tmp_nonempty(schema_name text, table_name text);
  FOR r IN
    SELECT table_schema, table_name
    FROM information_schema.tables
    WHERE table_type='BASE TABLE'
      AND table_schema NOT IN ('pg_catalog','information_schema')
  LOOP
    EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.%I LIMIT 1)', r.table_schema, r.table_name)
      INTO v_exists;
    IF v_exists THEN
      INSERT INTO tmp_nonempty VALUES (r.table_schema, r.table_name);
    END IF;
  END LOOP;
END
$$;
SELECT * FROM tmp_nonempty ORDER BY schema_name, table_name;