-- A neutralized copy (an Odoo.sh staging build, a dump) must never act on a
-- trading partner. Uploads and downloads still queued when the copy was made
-- would otherwise run from the copy: a file sent twice, or taken from the
-- partner before production reads it. They are cancelled, not deleted, so the
-- copy still shows them.
UPDATE queue_job
   SET state = 'cancelled',
       date_cancelled = now() AT TIME ZONE 'UTC'
 WHERE model_name = 'edi.exchange.record'
   AND method_name IN ('x12_send_job', 'x12_receive_process_job')
   AND state NOT IN ('done', 'failed', 'cancelled');
