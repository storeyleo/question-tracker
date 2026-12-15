ALTER TABLE bookmark_types ADD COLUMN colour TEXT NOT NULL DEFAULT '#3478D4'
    CHECK (length(colour) = 7 AND substr(colour, 1, 1) = '#'
           AND substr(colour, 2) NOT GLOB '*[^0-9A-Fa-f]*');

UPDATE bookmark_types SET colour = CASE sort_order % 6
    WHEN 0 THEN '#3478D4'
    WHEN 1 THEN '#E39A24'
    WHEN 2 THEN '#D94658'
    WHEN 3 THEN '#9062D4'
    WHEN 4 THEN '#159982'
    WHEN 5 THEN '#D1589A'
END;
