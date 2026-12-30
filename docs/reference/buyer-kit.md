# Verify a buyer kit offline

Use a kit when the recipient needs the
[inspection command](offline-inspection.md) without the managed web image.
One kit covers one release, operating system, CPU architecture and CPython
minor version. Only format 3 [private candidates](studio-candidate.md)
provide the signed dependency pins and supplemental notices used here.
Keep previous approved versions available in separate directories for rollback.

## Agree on trust and review

The release lead verifies the complete private candidate and confirms the
distribution terms. A recipient obtains the following **independently of
the kit** through an approved channel.

* The exact version, full commit SHA and web image platform of the release.
  The latter can differ from the buyer's computer.
* The expected signing principal and the approved OpenSSH allowed signers
  file for the `idta-smt-studio-candidate` namespace.
* Reviewed verification code from the same commit, in its repository layout.
  Use the trusted checkout to run these commands. Do not execute code
  supplied inside a transfer.
* The approved SHA-256 of `inventory.json` for this buyer platform. Wait
  for the reviewer to approve it after preparation.

The original release signature binds the verifier wheel, release record,
universal dependency lock and supplemental notices. The separate inventory
digest identifies the **selected** wheels and notices. A digest sent only
next to those files cannot establish the reviewer's decision.

## Assemble the files

Download the dependencies on a connected build machine matching the intended
buyer. Use a fresh, empty wheel directory. Keep the approved source and
release immutable throughout preparation.

```sh
python -m pip download --only-binary=:all: --require-hashes \
  --dest "$WHEELS" -r deploy/studio/buyer.lock
```

On the trusted release machine, provide the full verified candidate, the
download directory and a new kit path. Use the actual target, for example
`linux/amd64/cp314`, `linux/arm64/cp314` or `macos/arm64/cp311`.
The identifiers describe the recipient environment. The destination check
still has to establish actual wheel compatibility.

```sh
python3 deploy/studio/buyer_kit.py prepare \
  --source "$BUNDLE" --dependencies "$WHEELS" --output "$KIT" \
  --target "$BUYER_TARGET" --version "$VERSION" --commit "$COMMIT" \
  --image-platform "$PLATFORM" --signers "$APPROVED_SIGNERS" \
  --identity "$APPROVED_PRINCIPAL"
```

The command verifies the complete candidate. It then copies only the
release checksum list and signature, release record, verifier and selected
dependency wheels, locks, notices and inventory. All dependency hashes must
come from their own release pins. Built packages only, one wheel per name.
The filename tags must equal the tags in each wheel. A dependency requiring
a direct URL is refused. Repeating preparation for the same platform with
the same files yields the same inventory.

Review the exact wheel and notice hashes, any licence declarations and the
concatenated notices. The BaSyx 2.1.0 wheel needs the supplement in
`buyer-notices.txt`. A missing licence expression or the presence of a notice
does not determine distribution rights. Record the review and the printed
`inventorySha256`. Keep that decision outside the kit.

## Receive and install

Use a new private environment on an approved, disconnected computer with
OpenSSH signature support, a local account recognised by the operating system, 64-bit CPython and pip with
[installation reports](https://pip.pypa.io/en/stable/reference/installation-report/).
Use the approved inventory digest in `$BUYER_INVENTORY`. Mount the verified
transfer read-only in a dedicated location. Protect the trusted checkout,
signers file and interpreter from other writers.

Set `VERIFIER` to an unused absolute directory path below a private parent.
Two builds can share a version. If an earlier build is already installed,
pip can leave its files in place. Keep that environment for rollback.

```sh
(
set -eu
case "$VERIFIER" in
  /*) ;;
  *) echo 'Choose an absolute path for the new environment.' >&2; exit 1 ;;
esac
mkdir -m 700 "$VERIFIER"
python3 -I -m venv "$VERIFIER"
buyer="$VERIFIER/bin/python"
"$buyer" deploy/studio/buyer_kit.py verify "$KIT" --before-install \
  --inventory-sha256 "$BUYER_INVENTORY" \
  --version "$VERSION" --commit "$COMMIT" --image-platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL"
)
```

Stop on any nonzero exit. If setup failed, investigate the failure and
use a new path when retrying. The command checks the original signature,
the expected release, the local platform, every transfer file and a
[pip dry run](https://pip.pypa.io/en/stable/cli/pip_install/). It compares
every selected name and hash. The `--before-install` option requires a virtual
environment and stops if pip would skip any selected wheel. Look for
`installationPlan` in the result. Omit the option for a transfer audit that
ignores installed packages. An extra file, including a hidden one, must
be investigated before use. This check installs nothing. It does not cover
the server image or source archive omitted from the kit. Their verification
belongs to the release lead.

Only after independent approval and a successful result, install from the
same protected directory in the same environment. For these shell commands,
use absolute paths. The operating system's package index and pip cache are
unnecessary.

Choose a known delivery and the original request retained independently by
the buyer. Set `ORIGINAL` to the absolute path of that request JSON. Set
`DELIVERY` to the corresponding buyer ZIP or bare AASX. Use the same pair
for the verified installation and rollback. Repeat the pre-install check just
before installing so an intervening install stops the procedure. Never substitute a request
extracted from the received ZIP. This check compares the delivery to the
retained request. Run the separate agreed-quantity check when required.

```sh
(
set -eu
: "${ORIGINAL:?Set ORIGINAL to the retained request}"
: "${DELIVERY:?Set DELIVERY to the corresponding ZIP or AASX}"
for input in "$ORIGINAL" "$DELIVERY"
do
  if ! test -f "$input" || ! test -r "$input"; then
    echo 'Choose readable request and delivery files before installation.' >&2
    exit 1
  fi
done
buyer="$VERIFIER/bin/python"
"$buyer" deploy/studio/buyer_kit.py verify "$KIT" --before-install \
  --inventory-sha256 "$BUYER_INVENTORY" \
  --version "$VERSION" --commit "$COMMIT" --image-platform "$PLATFORM" \
  --signers "$APPROVED_SIGNERS" --identity "$APPROVED_PRINCIPAL"
PIP_CONFIG_FILE=/dev/null "$buyer" -I -m pip --isolated --require-virtualenv \
  --disable-pip-version-check \
  --no-input --no-cache-dir install --no-index --only-binary=:all: \
  --require-hashes --find-links "$KIT/wheels" -r "$KIT/install.lock"
"$buyer" -I -m pip check
"$buyer" -I -m idta_smt inspect "$ORIGINAL" "$DELIVERY"
)
```

Use a known approved delivery and compare the product, original and file
digests with the independent record. Repeat with a deliberately different
order and require refusal. Perform the separate quantity comparison whenever
the agreement requires it. Record the environment, commands, results and
installer. Switch to the new environment only after the results match.
For rollback, select the previously verified environment and repeat the same
positive and negative controls. Follow the [hash-checking guidance](https://pip.pypa.io/en/stable/topics/secure-installs/)
for any change to the build or installation process.

## Investigate a read-back difference

A required read-back that reports a difference blocks delivery. Compare the
reported path with the original supplier environment. Indices start at zero.
For example, `environment.conceptDescriptions[1].description[0].text` points
to the first description of the second concept description in that file,
even when the second reader returns the definitions in a different order.

The check matches root objects by exact, case-sensitive identifier. A change
that cannot be traced to one entry in an unordered collection points to the
collection. Inspect the complete collection in that case. Retain the original
file and its digest while resolving the difference with the intended receiver.
