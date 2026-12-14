-- Crop Sown records are linked to the Farmer record with their Farmer ID.

DO $link$
BEGIN
  IF to_regclass('public.g2p_register_crop_sowns') IS NOT NULL
     AND to_regclass('public.g2p_register_farmers') IS NOT NULL THEN
    UPDATE "public"."g2p_register_crop_sowns" c
       SET link_internal_record_id = f.internal_record_id
      FROM "public"."g2p_register_farmers" f
     WHERE f.functional_record_id = c.farmer_id
       AND f.record_status = 'ACTIVE'
       AND c.link_internal_record_id IS DISTINCT FROM f.internal_record_id
       AND (SELECT count(*) FROM "public"."g2p_register_farmers" x
             WHERE x.functional_record_id = c.farmer_id AND x.record_status = 'ACTIVE') = 1;
  END IF;
END
$link$;
