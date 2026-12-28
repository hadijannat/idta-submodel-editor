# Inspect a delivery offline

Use `idta-smt` to compare an AAS product with the **original buyer request you kept**. A supplier's ZIP may carry another request and its own report. The verifier checks the enclosed terms and recomputes its findings from the received bytes. It never uses the sender's verdict as the local result.

Use Python 3.11 or later. Install the private wheel in its own environment. The command needs no running editor or network access once dependencies are installed. For a disconnected machine, transfer a checked wheel and a complete set of dependency wheels built for that machine's operating system, CPU and Python version.

```sh
python3 -m venv verifier
verifier/bin/python -m pip install --no-index --find-links wheelhouse idta-smt
verifier/bin/idta-smt inspect original.request.json delivery.buyer.zip > outcome.json
```

On Windows the executables are under `verifier\Scripts`. The equivalent module command is `python -m idta_smt inspect original.request.json product.aasx`. The request must be JSON, at most 64 KiB. A bare AASX, JSON or XML product can be at most 20 MiB. A single-product buyer ZIP can be at most 22 MiB. Content, archive and attachment limits still apply.

| Exit | Result | What to do |
| --- | --- | --- |
| 0 | `passed` is true | Review warnings, guide scope, attachments and reader status before acceptance. |
| 1 | `passed` is false | Resolve errors with the supplier. Keep the original request unchanged. |
| 2 | Refused input or missing dependency | Read `code` and `message`. Correct the input or restore the verifier installation. Command syntax errors print usage to stderr. |

The JSON follows `inspection.schema.json` in the installed package. The report can contain private terms, product identifiers and file paths. Store it privately. It is unsigned. It cannot authenticate the supplier, establish regulatory compliance or demonstrate that another system accepted the product.

## Additional check for agreed quantities

A v2 field rule can check an article number while leaving supplier-defined
engineering units open. For a quantity agreed separately, have the buyer keep
an extra JSON file with the exact request digest, asset, submodel, property
semantic identifier, decimal string and unit reference. Create this record from
approved terms before seeing the delivery. Keep it with the original request.

```json
{
  "quantityAgreement": 1,
  "requestSha256": "e949946b1487ce6cc41ce0d913284e7659da65029cb7ca5e8e2ba1343b74792a",
  "globalAssetId": "urn:example:asset:p402:p08",
  "quantities": [
    {
      "submodelId": "urn:example:submodel:p402:p08",
      "semanticId": "urn:example:p402:nominal-pressure",
      "value": "6",
      "unitId": "http://qudt.org/vocab/unit/BAR"
    }
  ]
}
```

This example matches the synthetic P08 request. For other orders use the
SHA-256 of the buyer's original bytes, including any final newline. Run both
checks and require both exit codes to be zero.

```sh
idta-smt inspect original.json delivery.zip
idta-smt check-quantities original.json delivery.zip agreement.json
```

The second command requires an inspected single-product AASX delivery, a
matching request and a passing independent reader. Each listed property must
occur exactly once in the specified submodel, with one external semantic
reference and the agreed unit as its only supplemental reference. Only
`xs:decimal` properties without a value identifier are supported. The comparison
is deliberately literal. For example, `6.0` differs from `6`. There is no
conversion, tolerance or dictionary lookup. This is a limited bilateral
convention for selected quantities. It does not interpret other unit conventions
or check unlisted measurements. Review other requirements separately.

The agreement has a 64 KiB limit and allows up to 128 distinct pairs of
submodel and semantic IDs. The separate `quantityCheck` result returns
`passed`, input and product digests, the number expected and a list of failures
with a zero-based index where applicable. Exit 1 means a failed check. Exit 2
means refusal, including a different original request. A successful generic
`inspect` alone cannot establish that the separately agreed quantities match.

### Prepare the agreement in Studio

1. As a buyer with permission to issue requests, choose **Agree values
   and units**. Select the original v2 request for an AASX delivery. Studio
   sends the request to the configured service for validation. Compare the
   displayed SHA-256 with the retained file before entering any values.
2. Use the asset and submodel identifiers agreed with the supplier. For
   each measurement enter the property's semantic ID, the exact decimal
   text and the unit ID. The decimal separator is a point. Adding another
   row copies the previous submodel ID. Change it when needed.
3. Choose **Review agreement** and read every row, including the identifiers.
   Editing the list discards the preview. Download the agreement and check
   its SHA-256 before closing. The editor keeps these entries in memory only.
   Keep both originals with the buyer and communicate the approved terms
   through your usual controlled channel. The file carries no signature.

The issuer needs the supplier's intended identifiers in advance. Do not copy
values from an incoming delivery and use them as the acceptance criteria.
If you cannot send the request to the service, prepare the same JSON locally
as shown above and use the offline command.

### Use the same agreement in the browser

Choose **Inspect delivery** and upload the original request file. Use the
exact file kept when the agreement was prepared. Recreating it from a saved
revision can change its hash. Choose the supplier's AASX buyer ZIP, enable
**Check agreed values and units** and upload the agreement separately. Use
only a service approved for the three files.

**Save inspection** downloads a combined report. Accept it only if its
top-level `passed` is true and the site accepts the checks performed.
Individual failures refer to the buyer's list, numbered from one in the
interface and from zero in JSON. Replacing a file or changing the option
clears the previous result. The ordinary two-file workflow remains available
and states that it did not check a separate agreement. It cannot replace this
check if the buyer requires agreed quantities.

Repeat the two command-line checks on the identical inputs for an independent
comparison. Compare both outcomes and all hashes. The time of a fresh check
can differ. The browser also records how it selected the original. Store all
records privately and verify sender identity separately.

## Python API

```python
from idta_smt.verifier import StudioError, inspect_files, inspect_receipt

report = inspect_files("original.request.json", "delivery.buyer.zip")
# For bytes, the order is product, extension without the dot, original request.
# report = inspect_receipt(product_bytes, "aasx", original_bytes)
```

`StudioError` covers refused data. `ReleaseMismatch` is its guide-installation subtype. The public file and byte APIs return the same report as `POST /api/studio/inspect`. Only `checkedAt` depends on the time of the check. For a trusted integration, `assess_receipt` accepts an explicit guide-to-hash mapping and independent reader callable via `registry` and `probe`. It returns the verdict without `checkedAt` and `scope`. A stricter registry can reject a guide, and it cannot override the installed pins. Use `probe=None` to record that independent read-back is unavailable. A required read-back then fails the inspection with exit 1. When the reader is optional, its absence is reported as a warning. Only supply trusted reader implementations.

## Build from a reviewed checkout

For private releases with a format 3 record, use the
[buyer kit procedure](buyer-kit.md) to verify an exact, preselected set of
dependency wheels and notices on the destination computer. The procedure
below also supports development and earlier releases.

```sh
python3 -m pip install build
python3 -m build --outdir dist
python3 -m pip wheel --wheel-dir wheelhouse dist/idta_smt-*.whl
```

For a private candidate use the dependency hashes from its approved source.
Keep the verified Studio wheel separate from third-party dependencies. On a
matching connected workstation, download only binary wheels. The checked-in
lock was generated from the root project. Its first lines record the exact
regeneration command. Review any changes before a new build.

```sh
python3 -m pip download --only-binary=:all: --require-hashes \
  --dest wheelhouse -r deploy/studio/buyer.lock
```

On the offline machine, after [verifying the private bundle](studio-candidate.md#4-verify-before-loading),
work in a new environment. The second command uses the single verified project
wheel, whose hash is covered by the signed release manifest.

```sh
verifier/bin/python -m pip install --no-index --no-cache-dir --find-links wheelhouse \
  --only-binary=:all: --require-hashes -r deploy/studio/buyer.lock
verifier/bin/python -m pip install --no-index --no-deps "$BUNDLE"/idta_smt-*.whl
verifier/bin/python -m pip check
```

Build a wheelhouse on a connected machine matching the intended target. Verify the release and the transferred files under the site's software distribution policy. This package has no public package-index release. Its source is the same inspection code used by the existing Studio imports. The wheel contains the pinned guide resources and their notice, with the six direct dependencies declared in the root `pyproject.toml`. Supplier delivery generation, draft backup, the spreadsheet importer and the HTTP application are outside the distribution.
