# Releasing

A release is a tag `vMAJOR.MINOR.PATCH` on a commit of `main`. Pushing the tag runs the [release workflow](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/release.yml). It publishes the backend and frontend images to the GitHub Container Registry, signs them, records what they contain and how they were built, and creates a GitHub release with the changelog section, checksums and the matching source archive.

Use `vMAJOR.MINOR.PATCH-rc.N` for a release candidate. It is published the same way and marked as a pre-release.

## One version, many copies

`VERSION` in the repository root is the only version a person edits. Ten copies in eight other files repeat it: the backend project and runtime version, the frontend package and lockfile, the macOS bundle and the Kubernetes image tags. The service reports the runtime copy at `/health` and in the API description.

```sh
python3 .github/scripts/release_version.py set 1.1.0
python3 .github/scripts/release_version.py check
```

`set` rewrites every copy. `check` runs in CI on every pull request and fails when a copy differs from `VERSION`. The macOS bundle receives `MAJOR.MINOR.PATCH` without the `-rc.N` suffix, because its short version string allows only numbers.

## Cut a release

1. On a branch, run `release_version.py set` with the new version.
2. In `CHANGELOG.md`, rename the released entries from `## [Unreleased]` to `## [1.1.0] - YYYY-MM-DD` and start a new, empty `## [Unreleased]` above them.
3. Open a pull request, wait for CI and merge it.
4. Tag the merge commit and push the tag:

    ```sh
    git switch main
    git pull --ff-only
    python3 .github/scripts/release_version.py check --tag v1.1.0
    git tag --annotate v1.1.0 --message "IDTA Submodel Editor 1.1.0"
    git push origin v1.1.0
    ```

The workflow stops before publishing anything when the tag differs from `VERSION`, a copy disagrees, the changelog has no dated section for the version, the tagged commit is not on `main` or a release for the tag already exists. Fix the cause and publish a new version. A published version is never replaced.

## What the workflow publishes

| Output | Where | What it shows |
| --- | --- | --- |
| `ghcr.io/hadijannat/idta-submodel-editor-backend:<version>` and `-frontend:<version>` | Container registry | The images, labelled with version, commit, source and licence |
| Signature | Container registry, beside each image | Signed without a stored key through Sigstore: the certificate names this repository's release workflow and the tag |
| SPDX SBOM | Image attestation and release asset `*.spdx.json` | The operating-system and language packages in each image, recorded by BuildKit during the build |
| SLSA provenance | Image attestation and release asset `*.provenance.json` | The source commit, build parameters and base images, recorded by BuildKit in `max` mode |
| `idta-submodel-editor-<version>-source.tar.gz` | Release asset | The tagged source, for the MPL source offer described in [Licensing and distribution](licensing.md) |
| `SHA256SUMS` and `SHA256SUMS.sigstore.json` | Release asset | Checksums of every asset and a Sigstore bundle that signs them |

The release notes repeat the changelog section, list each image by digest and give the verification commands with the exact identity to expect.

## Verify a release

Install [cosign](https://docs.sigstore.dev/cosign/system_config/installation/) 3 or later. Use the digest from the release notes instead of the tag, because a digest cannot be moved.

```sh
cosign verify ghcr.io/hadijannat/idta-submodel-editor-backend@sha256:<digest> \
  --certificate-identity https://github.com/hadijannat/idta-submodel-editor/.github/workflows/release.yml@refs/tags/v1.1.0 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
docker buildx imagetools inspect ghcr.io/hadijannat/idta-submodel-editor-backend@sha256:<digest> \
  --format '{{ json .SBOM.SPDX }}'
```

For the downloaded assets, run in the download directory:

```sh
sha256sum --check --ignore-missing SHA256SUMS
cosign verify-blob SHA256SUMS --bundle SHA256SUMS.sigstore.json \
  --certificate-identity https://github.com/hadijannat/idta-submodel-editor/.github/workflows/release.yml@refs/tags/v1.1.0 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

A signature proves which workflow run built the artefact from which tag. It does not prove that the code is free of defects. Read the conformance results and the changelog for that.

## Before the first release

- After the first run, open each package's settings on GitHub and set its visibility to public. New packages start private, and `docker pull` fails for other users until then.
- Protect tags matching `v*` with a repository rule so that only maintainers can create them. Anyone who can push such a tag can publish a signed release.
- The workflow installs cosign through the Go module proxy, which checks it against the Go checksum database. Dependabot does not see this pin: update `COSIGN_VERSION` in the workflow by hand.

## Not covered yet

- The macOS app is still built and signed ad hoc on a developer machine. See the [macOS build guide](https://github.com/hadijannat/idta-submodel-editor/blob/main/desktop/macos/README.md).
- The PLC4X bridge image is not published.
- Images are built for `linux/amd64` only.
- The core is not yet published as a Python package.
