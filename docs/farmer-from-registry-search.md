# Farmer from the Farmer Registry (signed search)

Describes how a Farmer reaches this registry from the Farmer Registry ([Farmer lookup: identity and keys](farmer-enrichment.md) covers who signs the search). Almost all of it is OpenG2P's own pipeline and configuration.

```
Submit (Crop)                  Crop pipeline                                              Farmer Registry
 Farmer not here? ──notice──▶  ingest service ─▶ classify (Farmer ID, ADD) ─▶ enricher ──signed DCI search──▶ /dci/registry/sync/search
   (Farmer ID only)                                                                   ◀──signed answer──
                               Farmer intake form ─▶ approval ─▶ Farmer register

Farmer Registry change ──profile notice──▶ WebSub receiver ─▶ ingest ─▶ no Farmer here: the same intake
                                                                        Farmer here: signed search ─▶ change request ─▶ approval
```

* **The notice Submit sends** is the Farmer Registry's own farmer-only shape
  (`farmer-registry.farmer-profile.changed.v1`: event id and Farmer ID), given to the platform's ingest service in
  process. Data model `FARMER_REGISTRY_FARMER_PROFILE_CHANGED_V1`; its enricher,
  `G2PFarmerRegistryEnricherService` in `ingestion_pipeline/enricher_services`, holds the signed, consented search and
  replaces whatever the message carried with the Farmer Registry's signed answer. A farmer the Farmer Registry does
  not have, or has as inactive, fails the message and no Farmer is added. The same class answers the FAN and status
  checks at Submit and reactivation.
* **New farmer: an intake (form submission).** The pipeline's ADD fills the Farmer sections from
  `templates/crop_farmer_search_response_intake.j2` (seed `meta_data/register-metadata`).
* **Farmer already here: a change request.** An UPDATE of a known record is always a change request in the OpenG2P
  pipeline; a profile notice raises one for the identity section and then, if the status differs, one for the record status.
  The platform classifies an update to one section per message, so the profile fields an update must carry sit in the
  identity section: marital status is there as a read-only choice that holds the Farmer Registry's code (SINGLE, MARRIED,
  WIDOWED, DIVORCED, SEPARATED, UNKNOWN) and shows its word.
* **Approval is configuration.**
  * A new farmer arrives through a form only the pipeline fills, so its intake binding is an auto-approve policy
    (one stage whose `skip_if` is always true; the workflow engine approves without a task).
  * An update of a farmer already here is a change request on the identity section, whose binding is shared with
    staff edits. Its policy (`registry.change_request.cropsown-farmer.verified-update-skips-review`) has the two
    officer stages, each skipped only when `change_type` is `UPDATE` and `source` is `farmer-registry`. The
    pipeline sets `source` to `farmer-registry` only for a request it makes itself from the Farmer Registry's verified
    search answer, on the identity or the record status section. It is set in memory in that step and never read from a
    message, a payload or a stored row. Every other change, a staff edit included, still goes to two people.
  * The levels are the ministry's: edit that policy's stages in the AWE editor (a stage without `skip_if` is
    always required), point the binding at `registry.change_request.cropsown-farmer.default`, or at any policy
    it builds.
* **Submit, then approval.** A Crop record whose Farmer is not in the Farmer register is submitted as usual. With
  `REGISTRY_FARMER_REFERENCE_DCI_URL` set, Submit sends the notice above (`request_farmer`,
  `crop_intake_service.py`). The approval is refused until the Farmer has been added: the decision call is stopped
  before the workflow engine records it (`awe_proxy.py`), and each attempt asks again (at most one message per
  farmer a minute). Rejecting never waits. With the setting unset, such a record can be submitted but not approved.
  A FAN that is not the Farmer's own is refused at Submit, or at approval when the Farmer arrives later. A Farmer ID
  the Farmer Registry does not know never arrives, so the approver rejects it.
* **Intake auto-approve (accepted tradeoff).** The pipeline-only Farmer intake form is bound to a policy that
  approves without a task. What guards it is that no human can use that form and that the details come from a signed
  Farmer Registry message: the search answer the enricher verified, or the profile notice. Anyone who may post to
  the partner ingest API with the farmer-only notice can make the registry fetch that farmer, never choose what is
  stored. To require people, point the form's binding at the default intake policy.

## The Farmer's own change notice

For a farmer Crop already has, a profile notice only means "look again" (`pipeline_change_request.py`). From the notice
only the Farmer ID is used. The Celery worker asks the Farmer Registry with the signed search, compares the answer with
Crop's copy and makes a change request for what differs, first for the identity section, then for the record status. When
that request is finished it looks again; the message is done when the copy equals the answer. The history names
`Farmer Registry` as the requester. Approving the status change marks the farmer's active Crop Sown records with
`Farmer inactive in the Farmer Registry`, and clears that reason on reactivation.

* **Another request of the farmer is open.** The message waits, whatever section the request is on, because the platform
  approves the requests of a record in order only. It shows as `NOT_APPLICABLE` in Incoming Messages with the reason
  `Waiting for another request of farmer FR-...`, uses up no tries and holds up no other message. It is taken up again
  when the request is approved, rejected or cancelled, and also with the next notice and when the worker starts. A
  request made by a person is never approved, changed or closed here. If it is approved and the Farmer Registry says
  something else, the Farmer Registry's state is applied after it, as an entry of its own in the history.
* **Its own request is rejected or cancelled.** The message shows as FAILED and asks no more. The next notice does.
* **Older answers.** The approval time in the answer is compared with the newest answer already applied to the farmer;
  an older one changes nothing.
* **Emptied values.** A part of the name that the answer holds as empty is emptied in Crop, and the full name follows. A
  part that is missing from the answer changes nothing. Other fields that the answer leaves empty keep Crop's value.
* **Inactive farmers.** This search accepts an inactive farmer; Submit, approval and the intake forms still refuse one.
  Known limit: a reactivated farmer keeps the old inactive reason text.
* **The Farmer Registry does not answer, or the answer does not verify.** No request is made. The platform tries again
  about every 20 seconds and then shows the message as FAILED with the reason; the next notice for that farmer brings the
  whole state. The number of tries is the worker setting `REGISTRY_CELERY_WORKERS_WORKER_MAX_ATTEMPTS`, one try more than
  its value. It counts for every message, and the platform takes only four waiting messages in 20 seconds, failed ones
  among them, so a high number lets a few messages that can never succeed hold up the others. The platform's own value is
  5 (about two minutes); New Dev has 15 (about five minutes).

* **Known limits.** Two requests of the farmer that are rejected in the same instant wake nothing; the next notice or the
  start of the worker does. If a person makes a request in the moment between the last look and the creation of this
  one, its approval is refused until the person's request is decided. The approval engine sends it six times in about
  seven hours and then stops. The request then stays pending, and the notice keeps `Waiting for its own request of
  farmer FR-...`. An administrator of the approval engine finds the callback under Webhook deliveries as `exhausted`
  with status 422 and sends it again with Retry, after the person's request is decided.

A farmer who is `INACTIVE` and new to Crop gets `record_status` and the reason from a section that only the intake form
has (`cropsown_farmer_intake_status_section`), filled by `crop_farmer_search_response_intake.j2`.

On every approved farmer change the Farmer Registry also publishes `farmer-registry.farmer-profile.v1`: the farmer
id and the same `farmer_reference` block as the search answer (without the photo and the land list). The Crop
connector receiver wraps and signs it. A new Farmer becomes an intake (seed `97x`); a known one is looked up as above.
So an approved change in the Farmer Registry reaches Crop without anyone searching. Crop does not subscribe to the
farmer-only notice (`farmer-registry.farmer-profile.changed.v1`); Submit sends one of that shape to itself.

The profile notice is not consent-checked per request (the search is); it goes to whoever subscribes to the topic
at the WebSub hub. The topic is therefore seeded inactive in the Farmer Registry: enable it (`is_active`) only after hub subscriptions are
limited to the Crop connector and the ministry has accepted the exposure.

Origin: the notice is not signed by the Farmer Registry. The hub-to-connector call is authenticated (HMAC), but
the connector then signs the notice as the Crop partner, so the platform cannot tell who published it. A second
condition for enabling the topic is therefore that only the Farmer Registry may publish to it at the hub.

## Deployed by

| What | Where |
|---|---|
| Farmer topic `farmer-registry.farmer-profile.v1` | farmer-registry `50_outgestion.sql` |
| Partners and their keys | oan-helm `environments/*/values/commons-partners.yaml` |
| WebSub receiver of the profile notice | `ci/deploy/definitions.{newdev,staging}.yaml` |
| `REGISTRY_FARMER_REFERENCE_*` search settings, on the staff API and the Celery worker | oan-helm `environments/*/values/cropsown.yaml` |
| Seeds, template, policies, enricher | this package |

`REGISTRY_FARMER_REFERENCE_ASYNC_SEARCH_URL` is no longer read. The seeds and the WebSub receiver of the answer to
the earlier asynchronous search (`FARMER_REGISTRY_SEARCH_RESPONSE_V1`) are still there but nothing asks for such an
answer now; removing them needs a data migration and is left for a later change.

Consent: the Crop partner's Consent Manager policy must allow the subject type `farmer_id`.

## Platform gaps worked around (registry-platform 1.2.2-rc.625)

* `pipeline_change_request.py`: the platform stores every repeated delivery, so a Farmer notice with an event ID
  already stored returns the first receipt; the Celery worker lacks the section payload validator and never starts the approval
  workflow of a pipeline change request. Both are added for the Celery worker only; remove when the platform does them.
* The Farmer register's `post_ingest` no longer refuses writes: a Farmer can now be added by an approved intake.

## Python removed

The `farmer_reference` package. The signed search is in the enricher; the status follow-up and the repeated-notice
guard are in `pipeline_change_request.py`; the Submit and approval checks are in `crop_intake_service.py`; the local
parent link is in the Crop Sown domain service. The asynchronous search request is gone.
