#!/bin/bash
# Build the isolated validator and include only the selected app modules.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="$1"
stage="$out/service-src"
mkdir -p "$stage/app/routers" "$stage/app/services" "$stage/app/utils"
cd "$root"
cp backend/app/{config,errors}.py "$stage/app/"
cp backend/app/routers/studio.py "$stage/app/routers/"
cp backend/app/utils/upload_security.py "$stage/app/utils/"
cp -R backend/app/services/studio "$stage/app/services/"
# Exclude the full editor's discovery and network integrations.
touch "$stage/app/__init__.py" "$stage/app/routers/__init__.py" \
      "$stage/app/services/__init__.py" "$stage/app/utils/__init__.py"
cp desktop/macos/server.py "$stage/"
cd "$stage"
python -m PyInstaller --clean --noconfirm --onedir --name StudioService \
    --copy-metadata basyx-python-sdk --collect-data pdfminer --collect-all pypdfium2_raw \
    --hidden-import uvicorn.loops.asyncio --hidden-import uvicorn.protocols.http.h11_impl \
    --hidden-import uvicorn.lifespan.on --hidden-import python_multipart \
    --add-data "app/services/studio/resources:app/services/studio/resources" \
    --distpath "$out/service" --workpath "$out/service-work" server.py
