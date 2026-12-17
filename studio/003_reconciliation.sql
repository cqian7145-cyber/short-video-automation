ALTER TABLE credit_ledger ADD COLUMN unit TEXT NOT NULL DEFAULT 'video_credits'
    CHECK(unit IN ('video_credits','image_quota'));
UPDATE jobs SET state='needs_reconcile'
    WHERE state='accounted' OR (state='cleared' AND kind IN ('flow_video','flow_image') AND
        (json_extract(result,'$.provider_started_at') IS NOT NULL OR json_extract(result,'$.media_id') IS NOT NULL));
INSERT INTO credit_ledger(job_id,cap,state,updated,unit)
    SELECT id,1,CASE
        WHEN state IN ('queued','checking') THEN 'reserved'
        WHEN state IN ('failed','cancelled','cleared') THEN 'released'
        ELSE 'unknown' END,
        updated,'image_quota'
    FROM jobs WHERE kind='flow_image';
PRAGMA user_version=3;
