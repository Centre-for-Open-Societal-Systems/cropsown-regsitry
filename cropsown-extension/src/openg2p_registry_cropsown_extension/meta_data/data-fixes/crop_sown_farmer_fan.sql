-- Crop records saved with only a Farmer ID take the FAN of that farmer, so that a search by FAN finds them.
-- The register search reads search_text, so the FAN is added there too. Only empty FANs are written:
-- running this again changes nothing.
UPDATE "public"."g2p_register_crop_sowns" AS crop
SET "fayda_fan_id" = farmer."fayda_fan_id", "search_text" = concat_ws(' ', crop."search_text", farmer."fayda_fan_id")
FROM "public"."g2p_register_farmers" AS farmer
WHERE farmer."functional_record_id" = crop."farmer_id"
  AND COALESCE(TRIM(crop."fayda_fan_id"), '') = ''
  AND COALESCE(TRIM(farmer."fayda_fan_id"), '') <> '';
