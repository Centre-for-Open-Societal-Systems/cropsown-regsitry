# Test-only dependencies; the production images inherit unmodified runtimes.
FROM openg2p/openg2p-registry-celery:1.3.2 AS celery
FROM openg2p/openg2p-registry-partner-api:1.3.2 AS partner
FROM openg2p/openg2p-registry-staff-api:1.3.2
RUN pip install --no-cache-dir jsonschema==4.26.0 aiosqlite==0.21.0 pytest==8.4.2 pytest-cov==7.1.0 ruff==0.17.2 openpyxl==3.1.5
# The process-prefix test imports each platform process package. The staff API
# package is already in the base image; these two are published separately.
RUN pip install --no-cache-dir celery==5.6.3 xmltodict==1.0.4 openpyxl==3.1.5
COPY --from=celery /usr/local/lib/python3.12/site-packages/openg2p_registry_celery_worker /usr/local/lib/python3.12/site-packages/openg2p_registry_celery_worker
COPY --from=partner /usr/local/lib/python3.12/site-packages/openg2p_registry_partner_api /usr/local/lib/python3.12/site-packages/openg2p_registry_partner_api
