# IDTA Submodel Editor

[![CI](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/ci.yml/badge.svg)](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/ci.yml)
[![Docs](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/docs.yml/badge.svg)](https://github.com/hadijannat/idta-submodel-editor/actions/workflows/docs.yml)
[![Release](https://img.shields.io/github/v/release/hadijannat/idta-submodel-editor)](https://github.com/hadijannat/idta-submodel-editor/releases)
[![License: MPL 2.0](https://img.shields.io/badge/License-MPL%202.0-08786B.svg)](LICENSE.txt)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.18374723.svg)](https://doi.org/10.5281/zenodo.18374723)

**Define the requirements. Prepare the product. Check the delivery.** Supplier Studio connects a buyer’s versioned requirements to the Asset Administration Shell (AAS) that travels with a product. Work in English or German, locally or on your own server.

[Run locally](#run-locally) · [Try a buyer handoff](#try-a-buyer-handoff) · [Search IDTA templates](https://hadijannat.github.io/idta-submodel-editor/reference/studio-guides/#published-releases) · [API](docs/reference/api-endpoints.md#supplier-studio) · [Managed web pilot](docs/reference/managed-studio.md) · [macOS](desktop/macos/README.md) · [Documentation](https://hadijannat.github.io/idta-submodel-editor/)

[![Supplier Studio with pump P-402, actions for files, catalogues and buyer requests, and five versioned IDTA templates.](docs/features/supplier-studio-start.png)](docs/features/supplier-studio.md#choose-a-starting-point)

| I have | Start with | What to check |
| --- | --- | --- |
| A purchase specification | [Design requirements](docs/features/supplier-studio.md#design-buyer-requirements) | Choose exact IDTA releases, mark fields as required or recommended and issue a versioned request. |
| A buyer’s requirements | [Respond to a request](docs/features/supplier-studio.md#try-a-bilingual-buyer-request) | Confirm the AAS version, file format, required values and languages. |
| A delivery and my original order | [Inspect delivery](docs/features/supplier-studio.md#inspect-a-delivery-against-your-order) | Recheck the received file against the original terms, examine differences and save an inspection report. |
| A CSV or Excel product list | [Import a catalogue](docs/features/supplier-studio.md#check-a-product-catalogue) | Preview the rows and resolve duplicate identifiers before delivery. |
| An AASX, JSON, XML or buyer ZIP | [Check a file](docs/features/supplier-studio.md#check-an-incoming-file) | Inspect the contents, compare the receipt and decide whether to create a draft. |
| One template to fill | [Edit one template](#edit-one-template) | Confirm the patch on the form and export a product instance. |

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

### Design a request

In **Design requirements**, choose **Digital Nameplate v4.0**, search for `TypeNameOfProduct` and ask for text in `en` and `de`. Add delivery conditions and check the request. Give the downloaded JSON to your supplier and keep a copy with the purchase order. [Follow the worked example](docs/features/supplier-studio.md#design-buyer-requirements) or [try the ready-made request](docs/features/pump-v2.request.json).

### Try a buyer handoff

1. In Supplier Studio, select **Open example**. Pump P-402 needs a postal code. Compare **View source row** with the [example spreadsheet](frontend/public/studio-assets/example-catalogue.csv) and choose **Use 52062**.
2. Select **Review package**. Check the buyer rules, both attachments and the independent reader result. Choose **Buyer ZIP** to package the product with the checks and the example request.
3. In a fresh browser profile, choose **Check a file** and open the ZIP. Inspect the result, decide whether to apply the enclosed request and choose **Open as new draft**. Review the product again.

**Receiving a supplier’s ZIP?** Choose **Inspect delivery**, select the original JSON you issued, then select the ZIP. Studio checks the received bytes, compares enclosed terms and reports each unmet requirement. [Try the full example](docs/features/supplier-studio.md#fulfil-a-versioned-field-checklist) with a required German name and an optional French name.

**Try a change in requirements.** Load the [sample buyer request](docs/features/pump-buyer.request.json) on P-402. The buyer needs a German product name as well as an English one. [Follow the correction through to the recipient](docs/features/supplier-studio.md#try-a-bilingual-buyer-request).

The pump and markings are fictional. Use **New product** for real equipment. Keep draft backups and internal reports private. [Choose what to share](docs/features/supplier-studio.md#what-to-share).

### Edit one template

For a single submodel, open the classic editor and select **Digital Nameplate v4.0**. Check [Release in use](docs/features/template-ops.md#choose-the-release-for-a-delivery) against the order. Enter a product identifier in `UniqueProductIdentifier`, check the remaining fields and export an AASX or JSON instance. A PDF report is available when PDF export is enabled. The classic editor reads templates from the configured repository or local directory. Its available versions can differ from Studio’s bundled snapshot.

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

[The table of all 75 published lines](docs/reference/studio-guides.md) links each guide to its specification and source. It separates guided authoring from three checks on the latest published patches. **74** opened an original file, **49** passed the classic editor checks and **30** passed a separate buyer ZIP test using a synthetic classic export. These counts describe the fixtures. Review your own package and test it with the receiving system.

In the separate [Classic export matrix](docs/reference/conformance.md), **60 of 75** passed all six combinations of required or expanded synthetic values with standalone JSON, AASX with JSON and AASX with XML. Some cases include explicit choices about the source data. The unattended check above also tests rewriting a template.

When an export depends on missing files, competing definitions or the requested metamodel, see [the Classic source review](docs/features/template-ops.md#resolve-a-source-dependent-classic-export).

## How a package is checked

Use **Needs input** to find incomplete drafts. **Review pending** means a guide still has to load. **Ready to check** is the cue to run **Review package**. Inspect the results before sharing a file.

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


studio = Path("frontend/src/studio")
release = json.loads((studio / "clientRelease.json").read_bytes())["version"]
guides = json.loads(get("templates?guides=" + quote(release, safe="")))
pins = json.loads((studio / "guidePins.json").read_bytes())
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

[Trace a product through the code](docs/reference/product-workflow.md) to find where an edit is saved, a release is matched and a buyer ZIP is checked. The guide includes commands for testing the main steps.

[Measure Studio and compare a package after read-back](docs/reference/benchmarks-interoperability.md) with fictional products. The page states which kind of evidence each command produces and what was not measured.

For local development, use Python 3.11–3.15 and Node.js 20.19+ on the 20.x line, 22.13+ on the 22.x line, or 24+.
Node.js 23 falls outside the supported range of the frontend tools.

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
npm --prefix frontend run type-check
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

The editor’s own code is available under the [Mozilla Public License 2.0](LICENSE.txt). You can use it in a factory or integrate it into a commercial product. When you distribute a build, give recipients access to the covered source, including your changes, under MPL 2.0. Separate integration files without covered code can keep their own terms. Check dependency terms separately, particularly for PDF processing in the full backend.

[Distribution guide](docs/reference/licensing.md) · [Earlier MIT notice](LICENSES/MIT.txt) · [IDTA materials and attribution](backend/app/services/studio/resources/NOTICE.md)

**Cite the version you used.** See [CITATION.cff](CITATION.cff) for Hadi Jannatabadi, *IDTA Submodel Editor*. Include the release or commit in your citation. The [archived release](https://doi.org/10.5281/zenodo.18374723) retains its original terms.
