-- Explicit additive existing-database migration: run only on a restored copy first.
-- No existing identity, record, document, grant, approval or checkpoint is rewritten.
BEGIN;
ALTER TABLE IF EXISTS g2p_register_farmers ADD COLUMN IF NOT EXISTS fayda_fin varchar;
ALTER TABLE IF EXISTS g2p_register_history_farmers ADD COLUMN IF NOT EXISTS fayda_fin varchar;
ALTER TABLE IF EXISTS g2p_intake_form_farmers ADD COLUMN IF NOT EXISTS fayda_fin varchar;
ALTER TABLE IF EXISTS g2p_register_crop_sowns ADD COLUMN IF NOT EXISTS farmer_reference_status varchar;
ALTER TABLE IF EXISTS g2p_register_history_crop_sowns ADD COLUMN IF NOT EXISTS farmer_reference_status varchar;
ALTER TABLE IF EXISTS g2p_intake_form_crop_sowns ADD COLUMN IF NOT EXISTS farmer_reference_status varchar;
COMMIT;
