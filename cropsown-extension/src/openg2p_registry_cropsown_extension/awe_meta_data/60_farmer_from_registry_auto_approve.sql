-- Intake policy for a Farmer taken from the Farmer registry's search answer: no human review.
-- The answer is already signed by the Farmer registry, consent-filtered and checked against the Crop
-- registry's partner list before it reaches the pipeline, so the intake is approved by the workflow engine
-- itself. The one stage carries a skip_if rule that is always true; when every stage is skipped the engine
-- approves the request ("all_stages_skipped") and sends the usual request_approved callback.
-- To require a person again, point the form's binding in
-- meta_data/zz-oan/97v_farmer_from_registry_search.sql at registry.intake_form.cropsown.default.
INSERT INTO public.approval_policy (id,policy_key,version,name,description,status,artifact_type,created_by,forbid_self_approval,forbid_repeat_approvers,created_at,updated_at) VALUES
('f40b82fd-978c-5a3e-945c-93cdd7ce5af3','registry.intake_form.cropsown-farmer.auto-approve',1,'Farmer from Farmer registry - auto approve','Intake of a Farmer the Farmer registry answered for; approved without review','active','registry.intake_form','seed',FALSE,FALSE,NOW(),NOW())
ON CONFLICT (policy_key,version) DO NOTHING;

INSERT INTO public.approval_stage (id,policy_id,stage_order,name,mode,mode_value,sla_hours,parallel_group,skip_if,on_empty,on_breach,escalation_rules_json,created_at,updated_at)
SELECT '9baf48e3-ea21-5d17-b288-4dcb333d9632',p.id,1,'Auto approval','any-n',1,CAST(NULL AS integer),CAST(NULL AS integer),CAST('{"==": [1, 1]}' AS json),'block',CAST(NULL AS integer),'null',NOW(),NOW()
FROM public.approval_policy p WHERE p.policy_key='registry.intake_form.cropsown-farmer.auto-approve' AND p.version=1
AND NOT EXISTS (SELECT 1 FROM public.approval_stage s WHERE s.policy_id=p.id AND s.stage_order=1)
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.approver_rule (id,stage_id,rule_type,rule_value,kind,required,created_at,updated_at)
SELECT '7704e7c6-ef00-5b19-8519-f8071f8cd72e',s.id,'user','{"user_id": "admin"}'::json,'approver',FALSE,NOW(),NOW()
FROM public.approval_policy p JOIN public.approval_stage s ON s.policy_id=p.id AND s.stage_order=1
WHERE p.policy_key='registry.intake_form.cropsown-farmer.auto-approve' AND p.version=1
AND NOT EXISTS (SELECT 1 FROM public.approver_rule r WHERE r.stage_id=s.id AND r.rule_type='user')
ON CONFLICT (id) DO NOTHING;

-- Change request policy for a change the Farmer registry reports about a Farmer already in this registry
-- (the update half of the same flow): same one always-skipped stage, so the engine approves it itself.
-- THE SWITCH for how many levels of approval a ministry wants: the policy_key on the section bindings in
-- meta_data/zz-oan/97w_farmer_update_from_registry.sql (or the bindings in AWE Policy Configuration).
--   registry.change_request.cropsown-farmer.auto-approve   no review (this file)
--   registry.change_request.cropsown-farmer.default        two officer stages (awe_meta_data/20, 30)
-- or any policy built in the AWE policy editor with as many stages as the ministry decides.
INSERT INTO public.approval_policy (id,policy_key,version,name,description,status,artifact_type,created_by,forbid_self_approval,forbid_repeat_approvers,created_at,updated_at) VALUES
('8c8f0a72-3989-59ae-b687-e9698fccac11','registry.change_request.cropsown-farmer.auto-approve',1,'Farmer update from Farmer registry - auto approve','Change of a Farmer the Farmer registry reported; approved without review','active','registry.change_request','seed',FALSE,FALSE,NOW(),NOW())
ON CONFLICT (policy_key,version) DO NOTHING;

INSERT INTO public.approval_stage (id,policy_id,stage_order,name,mode,mode_value,sla_hours,parallel_group,skip_if,on_empty,on_breach,escalation_rules_json,created_at,updated_at)
SELECT '08589041-3a3b-5d7e-b79c-96bd08405b12',p.id,1,'Auto approval','any-n',1,CAST(NULL AS integer),CAST(NULL AS integer),CAST('{"==": [1, 1]}' AS json),'block',CAST(NULL AS integer),'null',NOW(),NOW()
FROM public.approval_policy p WHERE p.policy_key='registry.change_request.cropsown-farmer.auto-approve' AND p.version=1
AND NOT EXISTS (SELECT 1 FROM public.approval_stage s WHERE s.policy_id=p.id AND s.stage_order=1)
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.approver_rule (id,stage_id,rule_type,rule_value,kind,required,created_at,updated_at)
SELECT '2773a75c-9851-5bca-98c2-6f0d52e27629',s.id,'user','{"user_id": "admin"}'::json,'approver',FALSE,NOW(),NOW()
FROM public.approval_policy p JOIN public.approval_stage s ON s.policy_id=p.id AND s.stage_order=1
WHERE p.policy_key='registry.change_request.cropsown-farmer.auto-approve' AND p.version=1
AND NOT EXISTS (SELECT 1 FROM public.approver_rule r WHERE r.stage_id=s.id AND r.rule_type='user')
ON CONFLICT (id) DO NOTHING;
