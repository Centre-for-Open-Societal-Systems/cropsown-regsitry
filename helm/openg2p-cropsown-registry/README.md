# OAN Crop Sown Registry

OpenAgriNet (OAN) application developed in OAN repositories. This chart reuses the pinned OpenG2P registry platform.

| Source | GitHub repository |
| --- | --- |
| OAN application | [cropsown-regsitry](https://github.com/Centre-for-Open-Societal-Systems/cropsown-regsitry) |
| OAN Helm sources | [oan-helm](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/tree/main/charts/openg2p-cropsown-registry) |
| OAN dashboard component | [cropsown-registry-dashboard-api](https://github.com/Centre-for-Open-Societal-Systems/cropsown-registry-dashboard-api) |
| OAN dashboard component | [oan_cropsown_dashboard](https://github.com/Centre-for-Open-Societal-Systems/oan_cropsown_dashboard) |

The Helm chart name retains its `openg2p-` prefix to preserve the existing release
and resource names. It does not identify the application source owner. The
OpenG2P dependency repository contains reused platform templates; application
images and provenance are configured by this OAN chart.

Install a new release with Helm in the namespace that contains the Commons
releases. For example:

```sh
helm dependency build ./helm/openg2p-cropsown-registry
helm install cropsown-registry ./helm/openg2p-cropsown-registry --namespace cropsown \
  --create-namespace --set global.baseDomain=example.org
```

Set `global.baseDomain` to the domain served by the installation. Install
Commons Base as release `commons` and Commons Services as release
`commons-services` in this namespace. Partner keys are read from Partner
Management; the Keymanager service of Commons is not needed. Optional dashboard
components remain disabled until their images and configuration are provided.

### Secrets

Install Commons Base (`commons`) and Commons Services (`commons-services`) first
in this namespace. They create the required Secrets below. The listed keys are
the keys consumed by this chart; keep the Secret names and keys unchanged.

| Secret | Required keys | Created by |
| --- | --- | --- |
| `commons-keycloak` | `admin-password` | Commons Base |
| `commons-postgresql` | `postgres-password` | Commons Base |
| `commons-s3` | `root-user`, `root-password`, `readonly-user`, `readonly-password` | Commons Base |
| `awe-db-user` | `awe-db-user-password` | Commons Services |

The Crop chart creates its own `cropsown-registry-staff-portal` Secret with
`client_secret`, `cropsown-registry-awe-callback-hmac` with `hmac-secret`, and
the registry and ID-generator database Secrets during installation. They do not
need to be created first.

Optional Secrets are `commons-novu` (`api-key` and `novu-secret-key`, Commons
Base) when notifications are enabled, `commons-services-staff-portal`
(`client_secret`, Commons Services) for Partner Management admin calls,
`staff-portal` (`client_secret`, Commons Base) for legacy IAM calls,
`cropsown-registry-odk-credentials` (`username` and `password`, supplied by
the ODK operator) when the ODK integration is enabled, and the Farmer-reference
signing key Secret referenced
by `REGISTRY_FARMER_REFERENCE_SIGNING_KEY_FILE` when signed Farmer lookup is
configured.

See [included services](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/service-catalog.md),
[readiness](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/readiness.md) and
[Rancher instructions](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/rancher-dev.md).

The public hosts are `crop-registry`, `staff-crop` and `partner-crop` under
`global.baseDomain`; without a value the domain is `<namespace>.openg2p.org`. An ingress gateway
and its DNS/TLS configuration must be available for the selected domain.
See the service onboarding and enablement guide in `docs/service-onboarding.md`.

## Farmer lookup

The Crop Sown extension only checks that the Farmer ID named on an intake exists in
the Farmer Registry (a signed, consent-enforced DCI search) and keeps that Farmer ID,
and the Fayda Alias Number (FAN), on the record. Nothing about the farmer is copied here. The staff UI lookup uses
`global.farmerStaffApiUrl`; when it is empty, the form cannot run the lookup.
Set it in the server values to the Farmer Registry's public HTTPS staff API
address because Farmer runs in another namespace. It is configured by
`REGISTRY_FARMER_REFERENCE_*` variables, never by chart values:
`DCI_URL`, `SENDER_ID`, `SOURCE_ID`, `SIGNING_KID`, `SOURCE_KID`, `CONSENT_AUDIENCE`,
`CONSENT_CONTROLLER`, `CONSENT_PURPOSE`, `CONSENT_SCOPES`, the private key file
`SIGNING_KEY_FILE` (a Secret provisioned in the namespace) and the Farmer partner API's
response-signing public key, `SOURCE_PUBLIC_KEY` (PEM) or `SOURCE_PUBLIC_KEY_FILE`.
The seed loads approval policies on each run. A fresh install does not create
the sample approver accounts `alex.carter` and `nina.patel`. An administrator
must create approver accounts in IAM, assign the required roles and geography,
and update each AWE policy's approver list in the AWE administration portal.
The worker's `AWE_TOKEN_URL`, `AWE_CLIENT_ID` and `AWE_CLIENT_SECRET_FILE` let
ingestion workers start the approval workflow. The extension's deployment guard
(`ci/refactor/deployment_guard.py`) checks the rendered workloads before every deploy.
