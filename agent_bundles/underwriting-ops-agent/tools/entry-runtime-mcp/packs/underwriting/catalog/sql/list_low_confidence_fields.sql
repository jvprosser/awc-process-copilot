SELECT
  w.document_id,
  w.page_index,
  w.word_text,
  w.confidence,
  f.field_path,
  f.field_value
FROM "{catalog}"."{schema}".ocr_word w
JOIN "{catalog}"."{schema}".ocr_field f
  ON f.submission_id = w.submission_id
 AND f.document_id = w.document_id
 AND strpos(f.field_value, w.word_text) > 0
WHERE w.submission_id = ?
  AND w.word_text IS NOT NULL
  AND TRIM(w.word_text) != ''
  AND w.confidence < ?
ORDER BY w.confidence, f.field_path
