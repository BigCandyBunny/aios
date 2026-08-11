-- Knowledge Hub retrieval canary. Run by the estate watchdog; prints one integer.
--
-- Asks a question the corpus is KNOWN to answer and counts how many of the
-- known-good articles come back in the top 10. Healthy is 3; the watchdog
-- alarms below 2, which tolerates rank drift as the corpus grows but not a
-- retrieval failure.
--
-- This exists because on 2026-08-11 the KH answered "your knowledge hub has
-- nothing on this topic" — confidently, in well-formatted prose, after six
-- reported searches, over a corpus holding these three articles. Nothing was
-- down. HTTP 200, job status ok, no error anywhere. ILIKE simply cannot match
-- a paraphrase, and a wrong answer that reads like a right one is invisible to
-- every liveness check in the estate.
--
-- Deliberately SQL, not the agent: it must be free, deterministic and immune to
-- model variance. That bounds what it covers — see the watchdog comment for the
-- two gaps it does NOT close.
--
-- Author: Leif Naess

SELECT count(*) FROM (
  SELECT a.id
  FROM articles a,
       CAST(nullif(replace(CAST(plainto_tsquery('english', 'agentic AI process industries') AS text),
                           ' & ', ' | '), '') AS tsquery) q
  WHERE a.summarize_status = 'COMPLETED' AND a.search_tsv @@ q
  ORDER BY ts_rank(a.search_tsv, q) DESC
  LIMIT 10
) top WHERE top.id IN (1663, 9285, 8968);
