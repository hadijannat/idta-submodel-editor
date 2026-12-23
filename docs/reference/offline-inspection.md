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

## Python API

```python
from idta_smt.verifier import StudioError, inspect_files, inspect_receipt

report = inspect_files("original.request.json", "delivery.buyer.zip")
# For bytes, the order is product, extension without the dot, original request.
# report = inspect_receipt(product_bytes, "aasx", original_bytes)
```

`StudioError` covers refused data. `ReleaseMismatch` is its guide-installation subtype. The public file and byte APIs return the same report as `POST /api/studio/inspect`. Only `checkedAt` depends on the time of the check. For a trusted integration, `assess_receipt` accepts an explicit guide-to-hash mapping and independent reader callable via `registry` and `probe`. It returns the verdict without `checkedAt` and `scope`. A stricter registry can reject a guide, and it cannot override the installed pins. Use `probe=None` to record that independent read-back is unavailable. A required read-back then fails the inspection with exit 1. When the reader is optional, its absence is reported as a warning. Only supply trusted reader implementations.

## Build from a reviewed checkout

```sh
python3 -m pip install build
python3 -m build --outdir dist
python3 -m pip wheel --wheel-dir wheelhouse dist/idta_smt-*.whl
```

Build a wheelhouse on a connected machine matching the intended target. Verify the release and the transferred files under the site's software distribution policy. This package has no public package-index release. Its source is the same inspection code used by the existing Studio imports. The wheel contains the pinned guide resources and their notice, with the six direct dependencies declared in the root `pyproject.toml`. Supplier delivery generation, draft backup, the spreadsheet importer and the HTTP application are outside the distribution.
