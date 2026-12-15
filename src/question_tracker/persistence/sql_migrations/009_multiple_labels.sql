DROP INDEX uq_question_single_label;
ALTER TABLE topics ADD COLUMN font_size INTEGER CHECK (font_size BETWEEN 6 AND 32);
ALTER TABLE topics ADD COLUMN band_height INTEGER CHECK (band_height BETWEEN 1 AND 96);
