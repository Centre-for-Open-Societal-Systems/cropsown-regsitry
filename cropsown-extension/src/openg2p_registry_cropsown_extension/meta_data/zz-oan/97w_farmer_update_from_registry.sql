-- A Farmer the Farmer registry reports about that is already in this registry: a change request.
--
-- The answer to Crop's asynchronous search (and a change notice carrying the same farmer_reference block)
-- reaches the pipeline as in 97v_farmer_from_registry_search.sql. When a Farmer row with that Farmer ID
-- exists the platform classifies it as UPDATE and raises one Farmer change request, for the one section
-- whose pattern matches (the platform raises one request per message), from the same template (that
-- section's part of crop_farmer_search_response_intake.j2). The identity section is the one kept in step.
-- Approval follows the section bindings below: by default none (auto approve). To require people, change
-- the policy_key to registry.change_request.cropsown-farmer.default (two officer stages) or to a policy
-- the ministry builds in AWE with as many stages as it wants; nothing in code decides this.
-- Ids are uuid5 over the URL namespace of
-- https://oan.invalid/seed/inbound/farmer-registry.search-response.crop.v1/<row kind>.

INSERT INTO public.incoming_model_semantic_patterns ("semantic_pattern_id","data_model_id","register_id","intake_form_id","section_id","pattern_for_register","pattern_for_intake_form","pattern_for_section","key_path_for_business_payload","raw_payload_enricher_class") VALUES
('10e105e8-1a13-5658-8567-3d299f9ce42e','609e3d74-6701-5051-915e-c4a9b3c65b5b','fa120001-0000-4000-8000-000000000001',NULL,'cropsown_farmer_identity_section_01','$.body.header.action=>^on-search$','$.body.header.action=>^NEVER_CLASSIFY$','$.body.header.action=>^on-search$','$.body.message.search_response[0].data.reg_records[0]','G2PPassThroughEnricherService')
ON CONFLICT ("semantic_pattern_id") DO UPDATE SET "pattern_for_register" = EXCLUDED."pattern_for_register", "pattern_for_section" = EXCLUDED."pattern_for_section", "key_path_for_business_payload" = EXCLUDED."key_path_for_business_payload", "raw_payload_enricher_class" = EXCLUDED."raw_payload_enricher_class";

INSERT INTO "public"."g2p_registry_awe_policy_configurations" ("awe_policy_config_id","policy_scope","register_id","intake_form_id","section_id","policy_type","policy_key") VALUES
('7eb9c4f9-fc04-518d-bb82-4a9bc62b40b1','SECTION','fa120001-0000-4000-8000-000000000001',NULL,'cropsown_farmer_identity_section_01','registry.change_request','registry.change_request.cropsown-farmer.auto-approve')
ON CONFLICT ("awe_policy_config_id") DO UPDATE SET "policy_key" = EXCLUDED."policy_key";
