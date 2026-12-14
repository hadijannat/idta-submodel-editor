#!/bin/bash
# Build a local Apple Silicon application. Output is always outside the source tree.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="$1"
if [[ "$out" != /* || "$out" == "/" ]]; then
    echo "Choose an absolute output directory." >&2
    exit 2
fi
cd "$root"
mkdir -p "$out"
if [[ "$#" -lt 2 || "$2" != "--reuse-validator" ]]; then
    bash desktop/macos/build-service.sh "$out"
fi
(
    cd frontend
    VITE_STUDIO_STANDALONE=1 ./node_modules/.bin/vite build --outDir "$out/web" --emptyOutDir --sourcemap false
)
xcrun swiftc -swift-version 5 -parse-as-library -O -target arm64-apple-macosx14.0 \
    -framework AppKit -framework WebKit desktop/macos/Studio.swift -o "$out/SupplierStudio"
xcrun swift desktop/macos/Icon.swift "$out/Studio.iconset"
iconutil -c icns "$out/Studio.iconset" -o "$out/Studio.icns"
stage="$(mktemp -d "$out/build.XXXXXX")"
app="$stage/Supplier Studio.app"
resources="$app/Contents/Resources"
mkdir -p "$resources" "$app/Contents/MacOS"
cp "$out/SupplierStudio" "$app/Contents/MacOS/"
cp desktop/macos/Info.plist "$app/Contents/"
cp "$out/Studio.icns" "$resources"
ditto "$out/web" "$resources/web"
ditto "$out/service/StudioService" "$resources/Validator"
python desktop/macos/notices.py "$resources/Acknowledgements.txt"
codesign --force --sign - "$app"
codesign --verify --deep --strict --verbose=2 "$app"
echo "$app" > "$out/last-build.txt"
echo "$app"
