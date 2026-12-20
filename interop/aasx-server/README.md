# AASX Server interop lab

This is a local, synthetic, isolated lab only. All packages, requests and results come from synthetic fixtures on one developer machine. Nothing in this directory ships.

## Scope and licensing

- Upstream AASX Server source is Apache-2.0.
- `build.py` patches one C# file (`src/AasxCsharpLibrary/AdminShellPackageEnv.cs`) in a temporary copy and builds a derived image for local use.
- The patch adds a null check and sets `openPackage` after JSON deserialization.
- The upstream repository stays unchanged. No patch goes upstream, and no image is published or shipped.
- Scripts in this directory carry MPL-2.0 SPDX headers.

## Requirements

- Docker support for linux/arm64. The build downloads the pinned .NET SDK.
- Docker with BuildKit and a local Unix-socket context
- Git
- Python 3.11.13 or newer
- NuGet access during the image build

## Build and test

Run from the root of this repository with a fresh output path. Keep the printed local tag for the HTTP tests.

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT

  git clone --filter=blob:none --no-checkout https://github.com/eclipse-aaspe/server.git "$tmp/src"
  git -C "$tmp/src" cat-file -e b092dbed87d6dcb38a77d9b972d49f270e3bc0a9

  python3 interop/aasx-server/build.py "$tmp/src" ./image.id
  id=$(cat ./image.id)

  tag="p402-receiver-tmp:$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
  docker tag "$id" "$tag"
  echo "Local image $tag"

  f=backend/tests/fixtures/p402
  mkdir -p "$tmp/ctx/cases"
  cp interop/aasx-server/Program.cs interop/aasx-server/Dockerfile.test "$tmp/ctx/"
  cp "$f/one-json.aasx" "$f/one-xml.aasx" "$f/five-json.aasx" "$tmp/ctx/cases/"

  docker build --platform linux/arm64 --network=none \
    --build-arg RECEIVER="$tag" \
    -f "$tmp/ctx/Dockerfile.test" "$tmp/ctx"
)
```

Run the Python checks with `python3 -m unittest discover -s interop/aasx-server`.

## JSON startup import on 20 December 2026

P1. Stock JSON fails with 37×404 and does not open. Fixed JSON loads in derivative. Stock XML control returns data identical to fixed JSON.

GET by correct ID 37/37, 136/136 and 199/199 for standard, five-guide P402 and Loopline. Tested attachments 2/2 standard and 4/4 Loopline. Raw exact 35/37, 35/136 and 14/199. Five build tests passed on 3.11 and 3.14. C# direct and indirect passed for both file encodings, thumbnail and malformed JSON.

Extended attachments still return invalid media. Unchanged no-db GET always returns 500. RX5 to address model fidelity.

## Save and reopen

RX4a fixes how the local derivative writes AAS files. Earlier builds emitted internal serializer `$id` references on save, which produced malformed AAS JSON. Saves now go through the native AAS serializer instead. Any affected file should be re-exported from the original reviewed input. Never repair such files by only stripping the `$id` references. The tests confirm full structural equality of the P-402 model after one JSON resave, with both SVG attachments preserved exactly. They also confirm that fresh environment-only saves produce JSON and XML with the expected MIME types. This change makes no claim about converting attachments between formats.

The extended run covered 72 guide packages, both P-402 variants and the original Loopline battery. All 75 JSON models matched after save and reopen. To add cases, put synthetic packages with filenames ending in `-json.aasx` in the temporary cases directory before the test build.

## Native SQLite override (local derivative only)

In this local derivative only, stock NuGet restore flagged [GHSA-2m69-gcr7-jv3q](https://github.com/advisories/GHSA-2m69-gcr7-jv3q) for SQLitePCLRaw.lib.e_sqlite3 2.1.10. We replaced both Linux arm64 and x64 native libraries with those from [SourceGear.sqlite3 3.55.0](https://www.nuget.org/packages/SourceGear.sqlite3/3.55.0). The builder checks both SHA-256 digests. The process reported 3.55.0 on all three launches. The stock deps manifest and inactive runtime files remain in the base. This change makes no wider security claims.

Docker labels the stock image `linux/arm64`. Its .NET process reported `linux-x64` and mapped the x64 library under emulation. The original process selected system SQLite 3.45.1. The derivative explicitly selects the embedded provider. Only x64 has runtime evidence, and this lab requires x64 emulation on ARM hosts.

### Fresh SQLite Receiver Lab

The lab uses a fresh SQLite receiver database. Omitted administration and an explicitly present empty `{}` remain distinct. The value `[]` serves as an internal reserved marker in `AEmbeddedDataSpecifications` only for present empty administration, since embedded data specification lists require at least one entry. When all administration fields are SQL `NULL`, administration is absent and other fields stay untouched. Creator-only administration is preserved on submodel import. Validation covered 37 records in the dedicated control, including `{}` and creator-only cases. The old database is not reusable. Measurements for P-402 standard and extended and for Loopline cover both formats.

## AASX Server qualification

Run this from the repository root after installing the backend test dependencies.

```sh
PYTHONPATH=$PWD/backend STUDIO_AASX_TEST_IMAGE="$(cat ./image.id)" python -m pytest -q interop/aasx-server/qualify.py
```

The test uses synthetic inputs only. It verifies the image revision against the local Docker context and then starts a temporary server bound to 127.0.0.1. The server runs with SQLite, `--start-index 0`, dropped capabilities and version pin 3.55.0. After startup the test removes `reviewed.aasx` and retrieves each expected record by ID through the API. Nothing is deployed. The administration control covers 37 records.

## Range values

Query filters are unmodified. Filters read ValueSet.SValue, which keeps the original lexical value of each Range bound, including empty strings. The auxiliary NValue and DTValue columns are filled only for values that parse as finite numbers or valid dates and times. HexBinary bounds keep SValue only. The patch does not claim that SQL queries are equivalent to lexical comparison, and it performs no value conversion. It covers values loaded by the startup import only.


### Third-party code

Files in `patches/*.patch` contain excerpts from [Eclipse AASX Server](https://github.com/eclipse-aaspe/server/tree/b092dbed87d6dcb38a77d9b972d49f270e3bc0a9/src/AasxServerDB) (`src/AasxServerDB`, commit `b092dbed87d6dcb38a77d9b972d49f270e3bc0a9`), Copyright (c) 2019–2025 Contributors to the Eclipse Foundation, licensed under the [Apache License 2.0](../../LICENSES/Apache-2.0.txt). The patches include changes made for the Supplier Studio lab.

Our original Python and C# tests and Dockerfiles in this directory are licensed under MPL 2.0.
