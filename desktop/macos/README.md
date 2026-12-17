# Supplier Studio for macOS

This Apple Silicon build runs on macOS 14 or newer. It includes a local web workspace, [77 guided choices across all 75 published IDTA release lines](../../docs/reference/studio-guides.md) in the bundled snapshot, a searchable offline release catalogue, the AAS checkers and a native file and print interface. Opening the finished app requires no Python installation, Node.js, Docker or remote account.

Open **IDTA catalogue** for published and deprecated releases, earlier patches, the dated IDTA website comparison and an offline SHA-256 file check. Use **Guided in Studio** to start a product from one of the included templates, including IDTA 02034 and 02066. The classic editor link is available in the browser edition. Opening a specification or source link in the system browser needs a network connection.

## Build from the repository root

Use an Apple Silicon Mac with Xcode Command Line Tools, a Node.js release supported by `frontend/package.json` and `uv`. Downloading the build dependencies needs network access. The build directory below is new and separate from the checkout.

```sh
work="$(mktemp -d)"
uv venv --python 3.11 "$work/env"
source "$work/env/bin/activate"
uv pip install --python "$work/env/bin/python" -r desktop/macos/requirements-build.txt
(cd frontend && npm ci && npm run type-check)
bash desktop/macos/build.sh "$work/out"
app="$(cat "$work/out/last-build.txt")"
codesign --verify --deep --strict --verbose=2 "$app"
open "$app"
```

`build.sh` takes an absolute, dedicated output directory. It replaces the intermediate web and service builds under that directory. The optional second argument `--reuse-validator` requires an existing service build in the same directory. Rebuild the service after any change to the Python code, dependencies or template resources.

## Distribute a build

Keep the app with its matching source archive and include instructions for recipients. See the [distribution guide](../../docs/reference/licensing.md) for a release checklist. The **Supplier Studio → Acknowledgements** menu contains the MPL, the earlier MIT grant and credits for bundled materials. Builds use the isolated dependencies in `requirements-build.txt`.

## Use and verify

- In **Design requirements**, change an order, try to close the Designer and cancel. Quitting with an unsaved request should warn you. Check the request, save it locally and download a copy through the native file chooser.
- Follow the [product walkthrough](../../docs/features/supplier-studio.md). Test **Open example** → **Use 52062** → **Review package** → **Buyer ZIP**. Reopen the ZIP through **Open file** and check the reported file digest.
- The app starts a companion process on `127.0.0.1:49174` for its private window. If that port is in use, close the other instance and try again. A new session credential is generated on each launch. The companion serves the packaged assets and Studio endpoints only.
- Drafts use the app's local WebKit storage. Use **History** → **Back up draft** for important work. The separate browser editor uses its own storage.
- The package is ad hoc signed for local use. Distribution outside the development machine requires a suitable signing and notarization process. Bundled acknowledgements are in `Contents/Resources/Acknowledgements.txt`.

The service entry point is `server.py`. `Studio.swift` handles the window, startup handshake, local navigation, open and save panels and printing. The application uses the same Studio UI and Python checkers as the browser editor.
