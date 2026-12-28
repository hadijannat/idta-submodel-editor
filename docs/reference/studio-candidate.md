# Verify a private Studio candidate

This procedure builds a portable, single-platform [managed Studio](managed-studio.md)
image and the [offline inspection command](offline-inspection.md) from one committed
version. It does not publish to GitHub, a registry or PyPI. The organisation's
release lead decides whether the recipient may receive it. The
[public release workflow](releasing.md) keeps its separate Sigstore identity,
file set and approval checks.

## 1. Agree on the trust record

The recipient obtains these through an approved channel independent of the bundle.

* Exact version, full commit SHA, deployment platform and corresponding trusted Git history.
* A reviewed checkout of this verification code and its dependencies in
  `.github/scripts`. Never execute code from a received archive before verification.
* The expected signing principal, an OpenSSH allowed signers file with an
  independently verified key and the scope of that key's authority.
* The previous accepted digest, compatible configuration and tested rollback plan.

Use a dedicated release identity with restricted key access, key replacement
procedures and separate people for signing and installation. Follow the
[OpenSSH signature and allowed signers documentation](https://man.openbsd.org/ssh-keygen).
Restrict the key to namespace `idta-smt-studio-candidate`. A self-generated key
can demonstrate the mechanics in an isolated rehearsal. It establishes no
authority to distribute or accept an industrial release.

## 2. Prepare from a reviewed commit

The build uses a fresh local clone at HEAD. The root VERSION, all generated copies
and the dated changelog section must already agree. Make changes to these using
the [version procedure](releasing.md#prepare-a-version). Review source, notices
and rights before transferring anything. Run the tests on that commit.

Use Git, a trusted local Buildx builder with the OCI exporter, Python 3.14 and
a new build environment. The compiler lock includes the same Hatchling version
as the package. Run these commands from the trusted repository root.

```sh
work=$(mktemp -d)
python3.14 -m venv "$work/builder"
"$work/builder/bin/python" -m pip install --only-binary=:all: --require-hashes \
  -r deploy/studio/build.lock
"$work/builder/bin/python" deploy/studio/candidate.py prepare "$work/bundle" \
  --platform "$PLATFORM"
```

Choose `linux/amd64` or `linux/arm64` to match the site. Test each architecture
independently. The build downloads locked inputs and writes the following eight
payloads and a SHA256SUMS file to the new directory.

| Payload | Check before signing |
|---|---|
| Git source archive | The committed version and file contents match an independent Git export |
| Single-platform OCI tar | All blob digests, descriptor lengths, configured user, profile marker and application source match |
| SPDX image inventory | It comes from the same image subject as the deployed manifest |
| BuildKit provenance | Its platform, context, Dockerfile directory and revision match the approved build |
| Verifier wheel and source distribution | Both match the selected source and resources. The wheel record, entry point and dependency declarations agree. |
| NOTICES.txt | Includes project and reference credits, the font and browser dependencies, Python and Debian notices and their common licence files |
| candidate.json | Records version, commit, image index, runtime manifest, package metadata and inventory exceptions. Format 3 also binds the buyer dependency pins and supplemental notices. |

The [BuildKit statements](https://docs.docker.com/build/metadata/attestations/attestation-storage/)
bind the two evidence files to the image manifest. The inventory covers the image.
The separately installed Python dependencies vary by recipient system. Record and
review them as a [separate buyer kit](buyer-kit.md) for the target OS, CPU
and interpreter.

### Review the runtime inventory

For format 2 and 3 candidates, use the verification code in the approved source
revision. Retain the verifier belonging to each previous revision for rollback.
The checker reads the OCI layers without starting the container. It compares
the installed web distributions with the managed lock and compares their
names and versions and those of the Debian packages with the image SPDX
records. It checks the Python licence, resolves direct Debian documentation
links, and looks for package notices. The managed runtime excludes pip and
its bootstrap copy. A copy can still be present in the lower base layers.

1. Open `runtimeInventory.installedNotices` in `candidate.json`. Look up the
   distribution under `webDistributions` or `debianPackages`. Each entry gives
   the installed version and the file headings in `NOTICES.txt`. The SHA-256
   values identify the original files in the image.
2. Review every row of `runtimeInventory.reviewPointers`, including entries
   without links. The original scanner result is preserved. The scanner can
   produce several records for one library as well as a document root. Check
   embedded libraries, native components, matching source obligations and all
   base layers separately. A notice file alone cannot establish release rights.
3. For the SDK, compare the [upstream files](https://github.com/eclipse-basyx/basyx-python-sdk/tree/5754d62e09f7cfdc993205534d06240e5746a076)
   with the versioned supplement under `deploy/studio/third-party/`. The
   2.1.0 wheel omits the original LICENSE and NOTICE. The web image ships both.
   Supply the same supplement for the offline buyer when using that wheel.
4. Keep a dated decision per unresolved item. Record the component, version,
   source, notice path, reviewer, result and follow-up. If a package lacks
   evidence or required material, hold the delivery until the reviewer resolves it.
   See the [packaging checklist](licensing.md).

A change to the Python minor version, Debian layout, inventory scanner or
a lock marker may require a corresponding checker change. Review those changes
with the image upgrade. Tests use synthetic layers and the pinned SDK files.

## 3. Sign after review

The signing key stays with the approved signer. The signer reviews the release
record, the exact file list, the image and verifier receipts, test evidence,
licence decisions and any open security exceptions. Recalculate checksums before
signing and retain the signer and time in the change record.

```sh
ssh-keygen -Y sign -f "$RELEASE_KEY" -n idta-smt-studio-candidate "$work/bundle/SHA256SUMS"
```

Keep the ten regular files together in a protected, versioned store. Record the
manifest hash independently. Never include a private key, the trusted signers
file, a test realm, customer orders or a credential in this directory.

## 4. Verify before loading

A builder can use a restrictive umask such as `077`. Source files copied with
their original modes can then be unreadable by the service account, even in a
correctly signed archive. The managed build sets file modes on the copies and
imports the application factory as UID and GID 10001 with networking disabled.
The [BuildKit file mode syntax](https://docs.docker.com/reference/dockerfile/#copy---chmod)
supports setting read access and directory traversal separately.

The offline reviewer checks application entries under `/srv` in the archived
layers for that account. It requires readable ordinary files and readable,
searchable directories. If an earlier candidate fails, keep it out of service,
rebuild from the approved source and verify the replacement independently.
Do not start the service as root. The archive check cannot demonstrate startup,
mounted certificate access, authentication or readiness on the target host.
Repeat those checks after installation.

On another workstation, use Python 3.11 or later, Git and OpenSSH with detached
signature support. The approved commit must be available locally. No network
access or package installation is needed for verification.

```sh
python3 deploy/studio/candidate.py verify "$BUNDLE" \
  --version "$VERSION" --commit "$COMMIT" --platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL"
```

Stop on any nonzero exit. The command rejects an incorrect signature, a changed
file, an extra or missing asset, an unapproved version, a different platform
or a mismatch between the source, verifier, notices and image evidence.
It reads a fixed file set. It neither installs the wheel nor extracts the archive
into the working tree.

### Trace unresolved scanner entries

Run the following optional check from the same trusted checkout with the same
inputs. Keep the candidate directory unchanged. Place the report outside the
signed bundle.

```sh
WORK=$(mktemp -d)
python3 deploy/studio/review_notices.py "$BUNDLE" \
  --version "$VERSION" --commit "$COMMIT" --platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL" \
  > "$WORK/notice-evidence.json"
```

This command repeats the signature and source checks, then maps each scanner
entry without a licence declaration to evidence from the runtime image. It
compares the installed notice bytes and their digests with `NOTICES.txt`.
The report includes line numbers in that file and the exact SPDX package IDs.
It preserves the original inventory, including distinct records for the same
component and version.

| Exit | Meaning | Next action |
| --- | --- | --- |
| 0 | All selected entries have technical evidence | Submit the evidence for human review |
| 1 | At least one entry remains unmapped | Locate its source, notice and distribution terms |
| 2 | Evidence could not be verified | Stop and obtain a consistent signed bundle and review inputs |

A completed technical check leaves `releaseApproved` false. Keep unresolved
decisions open. The record covers the installed runtime. Inspect other image
layers, the browser, buyer packages and the source distribution separately.

1. Check the [SPDX declared and concluded fields](https://spdx.github.io/spdx-spec/v2.3/package-information/)
   independently. A document root groups scanner objects. Check its
   `DESCRIBES` relationship before treating it as a grouping record.
2. Follow the [Debian copyright files](https://www.debian.org/doc/debian-policy/ch-docs.html#copyright-information).
   Several installed packages can use one source package's notices. Keep
   each binary package and its version in the decision record.
3. For Python, compare the [installed RECORD hashes and sizes](https://packaging.python.org/en/latest/specifications/recording-installed-packages/#the-record-file)
   and the [distribution metadata](https://packaging.python.org/en/latest/specifications/core-metadata/#license-expression).
   Review supplemental SDK notices against their pinned source. A classifier
   and a wheel licence expression are different forms of evidence.
4. For libXau, follow the SPDX dependency to the Pillow wheel, confirm the
   matching component and dependency in the wheel's CycloneDX file and
   check the library bytes against the installed RECORD. Read the XAU section
   at the reported line. Review the library separately from the wheel.
5. The release reviewer records the exact package ID and image digest,
   supporting text, obligations, remaining actions, decision, name and date.
   Verify the final distribution against that record before authorising it.

### Compare installed Debian packages with current archive versions

This optional check requires a **connected verification host**. Use trusted
operator tools on that host. Preload the exact Python runtime base named by
`CHECKER` in `deploy/studio/check_os_updates.py` for `$PLATFORM`. It must be
available to the local Docker engine. Review changes to its digest alongside
the runtime pin. The check refuses to pull another image.

```sh
WORK=$(mktemp -d)
python3 deploy/studio/check_os_updates.py "$BUNDLE" \
  --version "$VERSION" --commit "$COMMIT" --platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL" \
  > "$WORK/debian-versions.json"
```

The check verifies the signed candidate and reads the distribution and dpkg
status directly from its OCI archive. It requires Debian 13, a matching
architecture and an exact match to the signed runtime package inventory.
It never starts the candidate. A separate unprivileged, read-only container
with temporary storage receives package names, architectures and versions
on standard input. It has no host mounts. It downloads the public Debian
`main` indexes for `trixie`, `trixie-updates` and `trixie-security` over HTTPS.
The package comparison runs locally. No buyer files or signing policy enter
the container. An offline recipient can ask the release operator to perform
this step on the same approved files.

[APT authenticates the indexes](https://manpages.debian.org/trixie/apt/apt-secure.8.en.html)
before [apt-cache madison](https://manpages.debian.org/trixie/apt/apt-cache.8.en.html)
lists available binary versions. The checker uses
[Debian version ordering](https://manpages.debian.org/trixie/dpkg/dpkg.1.en.html).
It records the three InRelease digests, publication and expiry times when
provided, exact image digests, package versions and the suites offering the
highest listed version. Keep this dated report outside the signed folder.

| Exit | Meaning | Next action |
| --- | --- | --- |
| 0 | All installed Debian versions match the newest versions listed | Continue the separate review of advisories and applications |
| 1 | At least one upgrade, unlisted package or version ahead of the archive | Reconcile every differing version and rebuild from an approved base when necessary |
| 2 | Unverified package set, failed fetch, expired metadata or invalid evidence | Stop and restore trusted inputs, connectivity and the correct clock before retrying |

The check never installs packages. It excludes Python wheels, software built
outside dpkg, the Node builder and application dependencies. A current package
may still have open advisories. Repeat the check before distribution and
whenever the package sources or image change. No outcome grants release
approval.

### Install the verified image

After successful verification, load the OCI tar in a clean local container store
or import it into the site's approved immutable registry. Compare the resulting
index digest with the verified `indexDigest`. A platform manifest digest is a
separate value. Stop if the tool drops attestations or rewrites the index.
Install the verified wheel and the reviewed dependency set in a clean environment
and run the [handoff matrix](../planning/11-phase-a.md#a2-reproduce-the-laboratory-matrix).
Use the wheel from the signed bundle in place of the locally built file.

### Check a local Docker installation against the signed inputs

Use the trusted local Docker context and a store that retains the OCI index and
its attestations. This additional check needs a Docker client and daemon that
expose the index and manifest descriptors and support
[platform-specific inspection](https://docs.docker.com/reference/cli/docker/image/inspect/)
(API 1.49 or later). Review the
[image store requirements](https://docs.docker.com/engine/storage/containerd/)
with the operator. A missing descriptor stops the review.

[Docker load](https://docs.docker.com/reference/cli/docker/image/load/) restores
image names along with their contents. Current private builds use separate
`studio-private-arm64` and `studio-private-amd64` repositories. Older archives
can give both platforms the same name. Import those in separate clean stores.
A new build of the same version and revision can also reuse a name. Start the
local test workers with the full verified index digest, never a tag. Preserve
the prior image and deployment record until rollback has been tested.

From the trusted checkout, run the following command after the independent
signature and installation steps. Use a new directory outside the signed bundle.
Treat the diagnostic as private operational evidence.

~~~sh
WORK=$(mktemp -d)
python3 deploy/studio/review_install.py "$BUNDLE" \
  --version "$VERSION" --commit "$COMMIT" --platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL" \
  > "$WORK/image-review.json"
~~~

The image-only result has `scope=image` and `checkedWorkers=0`. It confirms
the installed index and its selected manifest against the two separate signed
digests. For an existing pair of local workers, obtain their two full container
IDs independently from the deployment record. Repeat the check with both IDs.

~~~sh
python3 deploy/studio/review_install.py "$BUNDLE" \
  --version "$VERSION" --commit "$COMMIT" --platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL" \
  --worker "$WORKER_ONE" --worker "$WORKER_TWO" \
  > "$WORK/workers-review.json"
~~~

The paired result must say `scope=image-and-workers` and `checkedWorkers=2`.
The command reads each supplied worker by full ID. It checks the running state,
image reference, platform manifest, configured user, launch command, entrypoint,
working directory, read-only root, privilege flag, dropped capabilities and
`no-new-privileges`. It verifies the signed candidate before and after the
inspection. It does not start, load, pull, change or remove an image or worker.

An exit code of 0 records a match at the time of inspection. An exit code of
2 means the check could not establish a match. Keep the installation on hold
and investigate. Compare the count and selected IDs with the operator's expected
roster and retain that roster separately. The JSON omits worker IDs and command
arguments. This check relies on the selected daemon and cannot establish the
integrity of a host or detect an unlisted deployment. Review mounts, environment,
network policy, identity, live routing, health and recovery independently.
Use the cluster-specific checks for Kubernetes deployments.

## 5. Exercise upgrade and rollback

Use the [local rehearsal](managed-studio.md#repeat-the-local-rehearsal) with the
two verified digests. Retain the report, request SHA-256 values, restored product
digests, recovery timings, operator identities and decision. Rehearse on the
target infrastructure with the operator and buyer. Verify all credentials,
backups and receipt checks independently. A passing local rehearsal alone
cannot establish site readiness, a service guarantee or a technology readiness level.
