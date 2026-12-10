-- A neutralized copy keeps the Rithum login of the database it came from. Any
-- download or upload from it would reach the production account: Costco's
-- orders taken from production's inbox, or files sent a second time. The X12
-- backends lose their storage; reattach a test storage to use the copy.
UPDATE edi_backend
   SET storage_id = NULL
 WHERE backend_type_id IN (
       SELECT res_id
         FROM ir_model_data
        WHERE module = 'edi_x12'
          AND name = 'edi_backend_x12'
          AND model = 'edi.backend.type'
);
