# IDTA Submodel Editor Documentation

Prepare an Asset Administration Shell (AAS) for a buyer, starting with the files you have.
[Run locally](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md#run-locally) or [try the pump example](features/supplier-studio.md#try-a-complete-delivery).

## Choose a task

- [**Design a buyer request**](features/supplier-studio.md#design-buyer-requirements) Choose exact releases, set field rules and compare revisions before sharing.
- [**Prepare a delivery**](features/supplier-studio.md#try-a-bilingual-buyer-request) Load a buyer request, correct a missing translation and reopen the ZIP.
- [**Check incoming data**](features/supplier-studio.md#check-an-incoming-file) Inspect a package and separate the recipient’s files from private records.
- [**Process a catalogue**](features/supplier-studio.md#check-a-product-catalogue) Map a spreadsheet, preview updates and check a group of products.
- [**Edit one template**](features/template-ops.md#choose-the-release-for-a-delivery) Confirm the requested release and the identifier for the product instance.

[![Supplier Studio with the pump example, file and catalogue actions and five versioned quick starts](features/supplier-studio-start.png)](features/supplier-studio.md#choose-a-starting-point)

## Start Here

- [Find a published IDTA template](reference/studio-guides.md) by number, part or version.
- [Read the package checks](features/supplier-studio.md#how-to-read-the-checks) before sharing an export.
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
- [Product workflow in the code](reference/product-workflow.md)
- [Benchmarks and interoperability checks](reference/benchmarks-interoperability.md)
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
