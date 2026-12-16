# IDTA Submodel Editor

[![CI](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/ci.yml/badge.svg)](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/ci.yml)
[![Docs](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/docs.yml/badge.svg)](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/docs.yml)
[![Release](https://img.shields.io/github/v/release/hadijannat/idta-submodel-editor)](https://github.com/hadijannat/idta-submodel-editor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-08786B.svg)](LICENSE.txt)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.18374723.svg)](https://doi.org/10.5281/zenodo.18374723)

**Build an Asset Administration Shell (AAS) your buyer can check.** Start with a supplier spreadsheet, a datasheet or an existing AASX. Choose an IDTA submodel template, confirm proposed values against the source and reopen the exported package before sharing it.

[Run locally](#run-locally) · [Search the catalogue](https://hadijannat.github.io/idta-submodel-editor/reference/studio-guides/#published-releases) · [Supplier Studio](docs/features/supplier-studio.md) · [API](docs/reference/api-endpoints.md#supplier-studio) · [macOS](desktop/macos/README.md) · [Documentation](https://hadijannat.github.io/idta-submodel-editor/)

[![Supplier Studio editing the Digital Nameplate of pump P-402. The source spreadsheet suggests postal code 52062 and the delivery panel flags one field to fix.](docs/features/supplier-studio-workspace.png)](docs/features/supplier-studio.md#try-a-complete-delivery)

## Run locally

Use Docker Compose on a trusted development machine. The example runs without API keys. The first build downloads dependencies.

```sh
git clone https://github.com/hadijannat/idta-submodel-editor.git
cd idta-submodel-editor
docker compose up --build
```

Open [Supplier Studio](http://localhost:8080/studio) for a product or [the classic editor](http://localhost:8080/) for a template. The [API explorer](http://localhost:8000/api/docs) and [readiness probe](http://localhost:8000/health/readiness) run on port 8000. Stop the stack with `docker compose down`.

> [!IMPORTANT]
> The development stack publishes ports 8080 and 8000 and disables OIDC. Keep those ports private. For shared use, require HTTPS and authenticated access to the UI and API, including `/api/studio/*`. The Keycloak profile alone leaves the backend setting unchanged. Read [deployment settings](docs/reference/configuration.md) before exposing any service.

### Try a buyer handoff

1. In Studio, choose **Open example**. Pump P-402 has one missing value on its Digital Nameplate.
2. Select **View source row**. Compare the city with the supplier spreadsheet, then choose **Use 52062**.
3. Choose **Review package**. Check the buyer requirements, the files and the independent reader result. **Download AASX** saves the product. **Buyer ZIP** adds the review and the example request.
4. Open the ZIP with **Open file** in a fresh browser profile. Check the report, decide whether to apply the enclosed request and open a new draft. Run the review again.

The pump and markings are fictional. Use **New product** for real equipment. [Follow the walkthrough](docs/features/supplier-studio.md#try-a-complete-delivery) or [check an entire catalogue](docs/features/supplier-studio.md#check-a-product-catalogue).

### Edit one template

For a single submodel, open the classic editor and select **Digital Nameplate v4.0**. Enter a product identifier in `UniqueProductIdentifier`, check the remaining fields and export an AASX or JSON instance. A PDF report is available when PDF export is enabled. The classic editor reads templates from the configured repository or local directory. Its available versions can differ from Studio’s bundled snapshot.

[How the form is generated](docs/features/template-requirements.md) · [What an export contains](docs/reference/api-endpoints.md#what-an-export-contains)

## Find a template

In **IDTA catalogue**, paste `02017@1.2.2` for one patch or `02017 v1.2` for a release line. Paste a specification’s PDF filename or search by title, field, semantic ID, model filename or SHA-256. **Find by local file** compares the bytes on your device. The same file can appear in several releases. Confirm the intended version with your buyer.

| What you need | Start here |
| --- | --- |
| Product identification and documents | Edit a Digital Nameplate, attach files and check [delivery requirements](docs/features/supplier-studio.md#prepare-a-product). |
| Material and process data | Search for `02034 MaterialNumber` or `02066 APWT`, then [compare identifiers and set process variables](docs/features/supplier-studio.md#create-a-material-record-and-add-process-variables). |
| Battery data | [Assemble passport parts](docs/features/supplier-studio.md#assemble-a-battery-passport) and review conflicts in shared definitions. |
| Equipment and interfaces | [Link assets and capabilities](docs/features/supplier-studio.md#link-assets-and-describe-capabilities), [describe endpoints](docs/features/supplier-studio.md#connect-an-asset-interface) or [match AutomationML IDs](docs/features/supplier-studio.md#link-an-automationml-project). |

Studio offers **77 guided choices across all 75 published release lines** in the [pinned IDTA repository](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd). Each line covers one major/minor version of a template or part. Studio guides the newest patch of each line, both templates in 02001 and the earlier 02004 v2.0.3 patch. Search spans 235 releases including older patches and deprecated lines. See [which versions and variants are covered](docs/features/supplier-studio.md#where-the-idta-lists-differ), including 02008 and 02021.

[The table of all 75 published lines](docs/reference/studio-guides.md) links each guide to its specification and source. It separates guided authoring from three checks on the latest published patches. **74** opened an original file, **61** passed the classic editor checks and **19** passed a separate buyer ZIP test using a synthetic classic export. These counts describe the fixtures. Review your own package and test it with the receiving system.

## How a package is checked

| Stage | What to inspect |
| --- | --- |
| **Source** | Studio matches a guide to its release, semantic ID and source digest. Five quick starts load immediately. The other 72 plans load from the service on demand. |
| **Draft** | Check required fields, references, identifiers and buyer rules. Confirm proposed values and supply actual attachments. [See how files and drafts are handled.](docs/features/supplier-studio.md#data-handling-and-limits) |
| **Export** | Choose the target model and AASX format. Studio reopens the bytes and compares the environment and attachments. A separate BaSyx read can reveal a difference even when the file opens. |
| **Receipt** | Inspect digests and reader results, then reopen the buyer ZIP. [Read the checks](docs/features/supplier-studio.md#how-to-read-the-checks) and [compare receiver results](docs/features/supplier-studio.md#what-two-receiving-systems-returned) before sharing. |

[Compare 146 AASX packages across two receivers](docs/reference/studio-receivers-2026-12-15.csv) · [Test method and limits](docs/features/supplier-studio.md#what-two-receiving-systems-returned)

### Inspect the API

With the backend running, try this Python 3 example from the repository root. It requests Asset Interfaces Description 1.2.2 and checks the plan against both the server summary and the digest shipped with the client.

```sh
python3 - <<'PY'
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen


def get(path):
    with urlopen("http://localhost:8000/api/studio/" + path, timeout=15) as response:
        return response.read()


guides = json.loads(get("templates?guides=v6"))
pins = json.loads(Path("frontend/src/studio/guidePins.json").read_bytes())
key = "02017@1.2.2"
plan = get("guides/" + quote(key, safe=""))
digest = hashlib.sha256(plan).hexdigest()
if digest != pins[key] or digest != guides[key]["planSha256"]:
    raise SystemExit("Plan digest mismatch")
print(len(guides), "guides ·", key, "·", json.loads(plan)["root"]["element"]["idShort"])
PY
```

The current snapshot prints `77 guides · 02017@1.2.2 · AssetInterfacesDescription`.

The `guides` parameter preserves older client behaviour. Without it, the templates endpoint returns the three original guides. See the [API reference](docs/reference/api-endpoints.md#supplier-studio) for uploads, review requests and response types.

## Beyond one product

| Workflow | Tools |
| --- | --- |
| Inspect or migrate templates | [Template requirements](docs/features/template-requirements.md) · [Import, diff and migrate](docs/features/template-ops.md) · [Element types](docs/reference/element-types.md) |
| Map supplier data | [CSV and Excel mapping](docs/features/smart-mapper.md) · [PDF extraction](docs/features/magic-import.md) · [Semantic lookup](docs/features/semantic-lookup.md) |
| Present product information | [Passport mode](docs/features/passport-mode.md) · [Product carbon footprint](docs/features/pcf-calculator.md) |
| Connect engineering systems | [PLC4X bridge](docs/features/plc4x-bridge.md) · [Dataspace publishing](docs/features/dataspace-publishing.md) |

<details>
<summary><strong>Optional Compose profiles</strong></summary>

Run these from the repository root. Start only the services you need. External integrations may require credentials or additional setup.

| Service | Command |
| --- | --- |
| Background extraction worker | `docker compose --profile magic-import up` |
| Dataspace stack | `docker compose --profile dataspace up` |
| Mnestix on port 3001 | `MNESTIX_ENABLED=true docker compose --profile dataspace --profile mnestix up` |
| PLC4X bridge | `docker compose --profile plc up` |
| Keycloak on port 8081 | `docker compose --profile auth up` |

See [configuration](docs/reference/configuration.md) for flags and credentials. Keep health probes and metrics on a private network or behind access controls.

</details>

## Develop and verify

The React and TypeScript frontend talks to a FastAPI backend. The [macOS app](desktop/macos/README.md) packages the Studio workspace with a local checker. The [classic editor services](backend/app/services/) fetch templates, derive form schemas and rebuild the AAS model from user input. [Studio services](backend/app/services/studio/) handle release matching, review, packaging and reopening.

For local development, use Python 3.11–3.14 and Node.js 20.19+ on the 20.x line or 22.13+.

**Backend** · From the repository root in one terminal

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

**Frontend** · From the repository root in a second terminal

```sh
cd frontend
npm ci
npm run dev
```

**Local checks** · From the repository root with the backend environment active and frontend dependencies installed

```sh
PYTHONPATH=backend python -m pytest -q backend/tests
npm --prefix frontend run lint
npm --prefix frontend run test:unit
npm --prefix frontend run build
```

**Browser checks** · With both services running, start in the repository root

```sh
cd frontend
npx playwright install chromium
npm run test:e2e:smoke -- --project=chromium --retries=0
npx playwright test e2e/suites/suite-11-supplier-studio --project=chromium --retries=0
```

See [Contributing](CONTRIBUTING.md) and the [review playbook](docs/reference/review-playbook.md). For template changes, [rebuild the catalogue](docs/features/supplier-studio.md#reproduce-the-catalogue) and check the [coverage audit](docs/reference/template-coverage-audit.md).

[Continuous integration](.github/workflows/ci.yml) · [Browser matrix](.github/workflows/e2e-tests.yml) · [Fixture refresh](.github/workflows/fixtures-refresh.yml) · [Documentation build](.github/workflows/docs.yml) · [Report a security issue](.github/SECURITY.md)

## License and citation

[MIT](LICENSE.txt) · Hadi Jannatabadi, *IDTA Submodel Editor*. Use [CITATION.cff](CITATION.cff) for attribution or cite the [archived release](https://doi.org/10.5281/zenodo.18374723). Included template resources have [separate source and licensing notes](backend/app/services/studio/resources/NOTICE.md).
