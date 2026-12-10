# Farmer from the Farmer Registry (asynchronous search)

Describes how a Farmer reaches this registry from the Farmer Registry (`farmer-enrichment.md` covers the lookup identity and secrets). Almost all of it is OpenG2P's own pipeline and configuration.

```
Submit (Crop)            Farmer Registry                 Crop connector / pipeline
 Farmer not here? ──signed DCI search──▶ /dci/async/search (ACK)
                                          answer, signed, to topic
                                          farmer-registry.search-response.crop.v1 ──▶ WebSub receiver
                                                                          ──▶ /partner/ingest_data (signature checked
                                                                              against PARTNER_FARMER_REGISTRY)
                                                         classify ─ no Farmer row ─▶ ADD    ─▶ Farmer intake form ─▶ approval ─▶ Farmer register
                                                                  └ Farmer row ────▶ UPDATE ─▶ change request (identity) ─▶ approval ─▶ Farmer register
```

* **New farmer: an intake (form submission).** The pipeline's ADD fills the Farmer sections from
  `templates/crop_farmer_search_response_intake.j2` (seed `meta_data/zz-oan/97v_farmer_from_registry_search.sql`).
* **Farmer already here: a change request.** An UPDATE of a known record is always a change request in the OpenG2P
  pipeline; one request per message, for the identity section (seed `97w_farmer_update_from_registry.sql`).
* **Approval is configuration.** Both are bound to auto-approve policies (`awe_meta_data/60_farmer_from_registry_auto_approve.sql`):
  one stage whose `skip_if` is always true, so the workflow engine approves without a task. To require people, change
  the `policy_key` of the binding (the intake form binding in 97v, the identity section binding in 97w) to
  `registry.intake_form.cropsown.default`, `registry.change_request.cropsown-farmer.default` (two officer stages),
  or a policy the ministry builds in AWE with as many stages as it wants.
* **Submit.** With `REGISTRY_FARMER_REFERENCE_ASYNC_SEARCH_URL` set, a crop record whose Farmer is not in the Farmer
  register asks the Farmer Registry for it (`farmer_reference/request.py`) and is refused with "Submit again in a
  minute"; once the answer has added the Farmer, Submit goes through. Unset, behaviour is unchanged.

## Deployed by

| What | Where |
|---|---|
| Farmer PARTNER topic `farmer-registry.search-response.crop.v1` | farmer-registry `50_outgestion.sql` |
| Partner `PARTNER_FARMER_REGISTRY` and its key | oan-helm `environments/*/values/commons-partners.yaml` |
| WebSub receiver (`sign_registry_payload: false`: the Farmer already signed the answer) | `ci/deploy/definitions.{newdev,staging}.yaml` |
| `REGISTRY_FARMER_REFERENCE_ASYNC_SEARCH_URL` | oan-helm `environments/*/values/cropsown.yaml` |
| Seeds, template, policies | this package |

Consent: the Crop partner's Consent Manager policy must allow the subject type `farmer_id` (the sync lookup needs it too).

## Platform gaps worked around (registry-platform 1.2.2-rc.625)

* `pipeline_change_request.py`: the Celery worker lacks the section payload validator and never starts the approval
  workflow of a pipeline change request. Both are added for the Celery worker only; remove when the platform does them.
* The Farmer register's `post_ingest` no longer refuses writes: a Farmer can now be added by an approved intake.

## Python removed

`farmer_reference/validate.py` (the synchronous "does this Farmer exist" check) and the Fayda-to-Farmer-ID
resolver (`controllers/farmer_resolve.py`, `farmer_reference/resolve.py`, `POST /oan/farmer-reference/resolve`).
The iFarm integration now holds an event that has no Farmer ID until one is supplied (it no longer fills it from
the Fayda ID), and the sample-data loader reads the Farmer ID from this registry's Farmer register (a person
not there yet waits for the next run). Kept: `farmer_reference/lookup.py`, which the reactivation check uses.
