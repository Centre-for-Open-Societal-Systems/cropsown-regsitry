-- CropSown hangs under the Farmer register: Farmer is CropSown's master register,
-- so a Farmer record lists its CropSown records through the platform's record
-- hierarchy (link_internal_record_id -> Farmer internal_record_id).
--
-- The staff UI cannot set this once CropSown holds data (the platform silently
-- ignores master_register_id edits on a register with records), so it is set here.
-- The extension keeps link_internal_record_id equal to farmer_uuid on every new
-- row (farmer_reference.pending.link_farmer); existing rows are backfilled below.
-- Idempotent.

UPDATE g2p_register_definitions
SET master_register_id = 'fa120001-0000-4000-8000-000000000001'
WHERE register_id = '6b06a95a-9a6c-5a33-a33d-c1625716c59c'
  AND master_register_id IS DISTINCT FROM 'fa120001-0000-4000-8000-000000000001';

UPDATE g2p_register_crop_sowns
SET link_internal_record_id = farmer_uuid
WHERE farmer_uuid IS NOT NULL AND farmer_uuid <> ''
  AND link_internal_record_id IS DISTINCT FROM farmer_uuid;

UPDATE g2p_intake_form_crop_sowns
SET link_internal_record_id = farmer_uuid
WHERE farmer_uuid IS NOT NULL AND farmer_uuid <> ''
  AND link_internal_record_id IS DISTINCT FROM farmer_uuid;

DO $$ BEGIN
  IF (SELECT master_register_id FROM g2p_register_definitions
      WHERE register_id = '6b06a95a-9a6c-5a33-a33d-c1625716c59c')
     IS DISTINCT FROM 'fa120001-0000-4000-8000-000000000001' THEN
    RAISE EXCEPTION 'CropSown must have the Farmer register as its master register';
  END IF;
END $$;
