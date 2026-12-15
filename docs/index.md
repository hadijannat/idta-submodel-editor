# IDTA Submodel Editor Documentation

Build an Asset Administration Shell from supplier data and check the package before sharing it. [Run the editor locally](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md#run-locally), then [try the pump example](features/supplier-studio.md#try-a-complete-delivery).

[![Pump P-402 in Supplier Studio with the proposed postal code and delivery checks](features/supplier-studio-workspace.png)](features/supplier-studio.md)

## Start Here

- [Find a published IDTA template](reference/studio-guides.md) by number, part or version.
- New to the project: read [Features Overview](features/README.md)
- Configuring environments: [Configuration Reference](reference/configuration.md)
- Integrating programmatically: [API Endpoints Reference](reference/api-endpoints.md)
- Reviewing supported model elements: [Element Types](reference/element-types.md)

## Feature Guides

- [Supplier Studio](features/supplier-studio.md)
- [Template Requirements](features/template-requirements.md)
- [Smart Mapper](features/smart-mapper.md)
- [Magic Import](features/magic-import.md)
- [Template Operations](features/template-ops.md)
- [Passport Mode](features/passport-mode.md)
- [Semantic Lookup](features/semantic-lookup.md)
- [PCF Calculator](features/pcf-calculator.md)
- [Dataspace Publishing](features/dataspace-publishing.md)
- [PLC4X Bridge](features/plc4x-bridge.md)

## Reference Guides

- [Configuration Reference](reference/configuration.md)
- [API Endpoints Reference](reference/api-endpoints.md)
- [Element Types](reference/element-types.md)
- [Template Coverage Audit](reference/template-coverage-audit.md)
- [Review Playbook](reference/review-playbook.md)

## Operational Notes

- Swagger UI (`/api/docs`) is available when backend `ENV != production`.
- Mnestix browser is optional. Start it with `MNESTIX_ENABLED=true docker compose --profile dataspace --profile mnestix up`; it binds to `127.0.0.1:3001` by default.
- The `auth` profile starts Keycloak. Compose still sets `OIDC_ENABLED=false`. Protect the UI and all backend routes before sharing a deployment. See [Compose profile notes](reference/configuration.md#compose-profile-notes).
- Keycloak maps to host port `8081` by default (`KEYCLOAK_HOST_PORT`), so auth profile can run with frontend.

## CI and Automation

- CI pipeline: [`ci.yml`](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/ci.yml)
- Scheduled/manual E2E pipeline: [`e2e-tests.yml`](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/e2e-tests.yml)
- Fixture refresh workflow: [`fixtures-refresh.yml`](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/fixtures-refresh.yml)
- Docs build/deploy workflow: [`docs.yml`](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/docs.yml)
