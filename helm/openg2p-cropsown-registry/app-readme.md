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
helm install cropsown ./helm/openg2p-cropsown-registry --namespace cropsown \
  --create-namespace --set global.baseDomain=example.org
```

Set `global.baseDomain` to the domain served by the installation. Optional
dashboard components remain disabled until their images and configuration are
provided.

See [included services](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/service-catalog.md),
[readiness](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/readiness.md) and
[Rancher instructions](https://github.com/Centre-for-Open-Societal-Systems/oan-helm/blob/main/docs/rancher-dev.md).

The default service hosts use `<release>.<namespace>.openg2p.org`; set
`global.baseDomain` for the installation's public domain. An ingress gateway
and its DNS/TLS configuration must be available for the selected domain.
See the service onboarding and enablement guide in `docs/service-onboarding.md`.
