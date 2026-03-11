SELECT
    tc.table_schema,
    tc.table_name,
    tc.constraint_name,
    kcu.column_name,
    kcu.ordinal_position
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
    AND tc.table_schema = kcu.table_schema
WHERE tc.constraint_type = 'PRIMARY KEY'
ORDER BY tc.table_schema, tc.table_name, kcu.ordinal_position;


-- Method 1: Using information_schema (works across all databases)
SELECT
    tc.table_schema AS source_schema,
    tc.table_name AS source_table,
    tc.constraint_name,
    kcu.column_name AS source_column,
    ccu.table_schema AS target_schema,
    ccu.table_name AS target_table,
    ccu.column_name AS target_column
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
    AND tc.table_schema = kcu.table_schema
LEFT JOIN information_schema.constraint_column_usage ccu
    ON ccu.constraint_name = tc.constraint_name
WHERE tc.constraint_type = 'FOREIGN KEY'
ORDER BY source_schema, source_table;

-- Method 2: Using PostgreSQL system tables (more reliable)
SELECT
    constraint_name,
    table_schema,
    table_name,
    column_name,
    foreign_table_schema,
    foreign_table_name,
    foreign_column_name
FROM information_schema.referential_constraints rc
JOIN information_schema.key_column_usage kcu
    ON rc.constraint_name = kcu.constraint_name
    AND rc.constraint_schema = kcu.table_schema
JOIN information_schema.constraint_column_usage ccu
    ON rc.unique_constraint_name = ccu.constraint_name
WHERE rc.constraint_schema NOT IN ('pg_catalog', 'information_schema')
ORDER BY table_schema, table_name;

-- Method 3: Using system catalogs (most direct and fastest)
SELECT
    constraint_name,
    table_name,
    column_name,
    foreign_table_name,
    foreign_column_name
FROM (
    SELECT
        (SELECT relname FROM pg_class WHERE oid = con.conrelid) AS table_name,
        (SELECT attname FROM pg_attribute WHERE attrelid = con.conrelid AND attnum = ANY(con.conkey)) AS column_name,
        (SELECT relname FROM pg_class WHERE oid = con.confrelid) AS foreign_table_name,
        (SELECT attname FROM pg_attribute WHERE attrelid = con.confrelid AND attnum = ANY(con.confkey)) AS foreign_column_name,
        constraint_name
    FROM (
        SELECT
            con.oid,
            con.conrelid,
            con.confrelid,
            con.conkey,
            con.confkey,
            conname AS constraint_name
        FROM pg_constraint con
        WHERE contype = 'f'
    ) con_info
) fk_info
ORDER BY table_name;