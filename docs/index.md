# IDTA Submodel Editor Documentation

Build an Asset Administration Shell from supplier data and check the package before sharing it. [Run the editor locally](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md#run-locally), then [try the pump example](features/supplier-studio.md#try-a-complete-delivery).

[![Pump P-402 in Supplier Studio with the proposed postal code and delivery checks](features/supplier-studio-workspace.png)](features/supplier-studio.md)

## Start Here

- [Find a published IDTA template](reference/studio-guides.md) by number, part or version.
- [Choose a workflow](features/README.md) for a single template or a complete product.
- [Check deployment settings](reference/configuration.md) before sharing a service.
- [Load and verify a guide through the API](reference/api-endpoints.md#select-a-release).
- [Inspect supported model elements](reference/element-types.md).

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
- Start the optional Mnestix browser with `MNESTIX_ENABLED=true docker compose --profile dataspace --profile mnestix up`. It binds to `127.0.0.1:3001` by default.
- The `auth` profile starts Keycloak. Compose still sets `OIDC_ENABLED=false`. Protect the UI and all backend routes before sharing a deployment. See [Compose profile notes](reference/configuration.md#compose-profile-notes).
- Keycloak maps to host port `8081` by default (`KEYCLOAK_HOST_PORT`), so auth profile can run with frontend.

## CI and Automation

- [Continuous integration](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/ci.yml)
- [Scheduled and manual browser tests](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/e2e-tests.yml)
- [Fixture refresh](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/fixtures-refresh.yml)
- [Documentation build and deployment](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/docs.yml)
