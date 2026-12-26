# Releasing and verifying the editor

The [release workflow](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/workflows/release.yml) distributes two Linux AMD64 images and eight named assets. Its scope is the backend and frontend. The macOS application, PLC4X bridge and Python package have separate distribution decisions.

For the authenticated Studio-only image and the offline verifier, follow the [private candidate procedure](studio-candidate.md). It uses a separate trust record and does not change the public release file set.

## Verify a download

Obtain the expected tag and full 40-character commit ID from the approved change record. Use a reviewed checkout of the verification scripts. Running a script from the unverified archive would let that archive choose its own trust rules.

The recipient needs Python 3.11 or later, [Cosign](https://docs.sigstore.dev/cosign/verifying/verify/) v3.1.6 and [Crane](https://github.com/google/go-containerregistry/tree/main/cmd/crane) v0.22.1. Registry reads and Sigstore trust material require network access. For private images, authenticate a registry reader first. The commands below run from the trusted checkout. Set `TAG` and `COMMIT` independently before running them.

```sh
set -eu
: "${TAG:?approved version tag}" "${COMMIT:?approved commit SHA}"
mkdir dist
gh release download "$TAG" --repo hadijannat/idta-submodel-editor --dir dist
python3 .github/scripts/verify_release.py dist --tag "$TAG" --commit "$COMMIT"
```

Keep the directory private and unchanged while checking it. The verifier expects exactly these eight regular files.

| Download | Check |
| --- | --- |
| `SHA256SUMS` and `SHA256SUMS.sigstore.json` | Cosign checks the signed manifest against the GitHub Actions issuer, the exact upstream release workflow at the requested tag and the expected workflow commit. |
| `idta-submodel-editor-<version>-source.tar.gz` | The signed checksum, Git archive commit and embedded `VERSION` must agree. |
| `images.txt` | Two upstream GHCR references, backend then frontend. Each uses an immutable SHA-256 digest and must independently pass the same Cosign identity checks. |
| Two `*.spdx.json` and two `*.provenance.json` files | Every downloaded report must match the predicate retrieved from its signed image index. |

The checker recomputes all six payload hashes using a fixed list of names. It checks the signed index, the Linux manifest and configuration, the attestation manifest and each in-toto subject. It requires the expected source, revision, version and component labels, a populated SPDX 2 inventory and BuildKit SLSA v1 provenance for the same component and commit. See [Docker's storage format](https://docs.docker.com/build/metadata/attestations/attestation-storage/) and [build provenance](https://docs.docker.com/build/metadata/attestations/slsa-provenance/).

A nonzero exit means stop. Keep the failed bundle for diagnosis. Avoid partial downloads, relaxed certificate checks and unverified version aliases. Deploy the two digest references from the verified `images.txt` together. Store the approved commit, assets, verification output and previous digest pair with the release record.

The inventory is SPDX. A buyer requiring CycloneDX needs a separately generated and validated CycloneDX artifact before acceptance. A signed build record does not establish a SLSA maturity level, application conformance or fitness for a site.

## Before the first tag

1. Restrict creation of `v*` tags to release maintainers. The workflow requires [`GITHUB_REF_PROTECTED`](https://docs.github.com/en/actions/reference/workflows-and-actions/variables) to be true. Confirm the ruleset content separately. Block updates and deletion. Protect `main` and review any change to the workflow and verifier. A workflow embedded in an untrusted tag could change its own checks.
2. Enable [GitHub release immutability](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases). The [settings query](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository) needs administrative read access. Verify it as a maintainer and keep that permission out of the workflow. Restrict registry writers to this workflow. The two registry writes and GitHub publication are separate operations. GitHub release protection alone does not lock GHCR aliases.
3. Confirm runner access to GHCR, GitHub OIDC and Sigstore. Grant recipients read access to both GHCR packages according to the agreed distribution policy. Test with a separate reader account.
4. Maintain the pinned BuildKit and scanner digests and the Cosign and Crane versions in the workflow. The Go tools are installed using the Go module checksum database. Rehearse a candidate after changing any of them.

### Record the repository controls before tagging

Run this from a trusted checkout outside GitHub Actions. Use an account with
administrative read access and visibility of the bypass lists. Keep the output
with the review. The script makes only GET requests to the upstream repository
on GitHub.com and refuses to replace an existing report.

```sh
work=$(mktemp -d)
python3 .github/scripts/release_policy.py --output "$work/release-policy.json"
```

The proposed publication profile uses two active [rulesets](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)
covering `refs/tags/v*`, without exclusions. One restricts creation to the
[repository administrator role](https://github.com/integrations/terraform-provider-github/blob/main/docs/resources/organization_ruleset.md#bypass_actors).
The other forbids changes and deletion with an empty bypass list. Separating
them avoids extending a creator's exception to edits. The checker verifies
the main branch's protection flag and [immutable release setting](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository).
Hidden exceptions, a different tag ruleset arrangement, an unavailable API
or any failed comparison require review. A passing result says nothing about
the identities of administrators, required reviewers, package writers,
previous releases or the contents of the next release.

Check the administrator list, branch protection details, latest release job
and registry access separately. Once a protected tag exists, use a fresh
version for a changed build. Do not remove protections to move a tag.

## Prepare a version

The root `VERSION` file drives the backend runtime, frontend, packaging and example deployment tags. Use a numeric version or a candidate ending in `-rc.N`. The macOS short version uses only the three numeric components. Keep the optional dataspace initialization, worker and scheduler on the API image tag. After setting a version run the rendered component test before packaging.

```sh
python .github/scripts/verify_kubernetes_component.py
```

```sh
python3 .github/scripts/release_version.py set 1.1.0-rc.1
python3 .github/scripts/release_version.py check
```

Move the released entries from `## [Unreleased]` to one dated section such as `## [1.1.0-rc.1] - 2027-01-15`. Keep a new Unreleased section for later work. Check the notes, open a pull request and wait for CI and review.

```sh
python3 .github/scripts/release_version.py check --tag v1.1.0-rc.1
python3 .github/scripts/release_version.py notes
python3 -m unittest discover -s .github/scripts -p 'test_release*.py'
```

After approval, the release maintainer tags the reviewed commit on `main` and pushes the new tag. A candidate is marked as a GitHub pre-release.

## What publication checks

1. The workflow accepts a newly created upstream version tag. It checks the version copies, dated notes, local commit, main ancestry and remote tag, including annotated tags. A failed API call or visible prior release stops the job.
2. The builder pushes by digest, generates SPDX and maximum-mode SLSA v1 evidence, and signs the two indexes using GitHub OIDC. Build secrets must stay out of build arguments because provenance can expose them.
3. A separate job verifies both images and constructs a signed download. The publishing runner has no OIDC signing permission. It downloads the completed bundle and runs the same recipient command.
4. The publisher checks for existing releases including drafts and verifies both target digests before assigning version aliases. It rechecks the registry results and remote tag and creates a draft against the existing tag.
5. The publisher reads the draft back from GitHub. All eight [asset digests](https://docs.github.com/en/rest/releases/assets#get-a-release-asset), names, sizes and upload states must agree with the verified files. It checks the remote tag and prerelease flag, then publishes that exact draft by numeric ID. It rechecks the tag, ID, assets and immutable flag on the published release. These checks use the existing publishing job permissions. The separate administrator check stays out of the workflow.

A failed draft check leaves the draft for review. A post-publication failure can leave an already visible release. Stop distribution, alert the release owner and compare the retained signed bundle with a fresh download. Quarantine both image aliases pending review. Resolve content changes through a new version. [GitHub release immutability](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases) applies on publication. Access to the draft and the period between the checks must stay restricted.

For an interrupted publication, retain the original bundle and inspect both registry destinations. A retry of the publishing job can reuse the same verified digests and complete a missing alias. A different digest, a moved tag or an existing GitHub draft or release blocks publication. Resolve an orphaned draft under maintainer review. Use a new version for a different build. Never retag a published release.

## Roll back a deployment

Verify the previous supported bundle again and check that database and configuration changes permit downgrade. Restore a compatible snapshot if required. Switch both workloads to the retained previous digest pair. Check readiness, the version at `/health`, a frontend asset and a known buyer inspection through the deployed route. Compare the receipt to its retained reference and record the recovery time. If either component fails, stop traffic and follow the site's recovery plan. Do not move release tags to roll back a deployment.
