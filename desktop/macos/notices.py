"""Assemble the credits and upstream licence text distributed with the local app."""

import importlib.metadata
import re
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    parts = [
        "Supplier Studio · Source and licences",
        "This build includes the editor's code under MPL 2.0. "
        "For the corresponding source, see the source archive supplied with "
        "this distribution or the matching revision at "
        "https://github.com/hadijannat/idta-submodel-editor.",
    ]
    for title, path in (
        (
            "IDTA and contributors",
            ROOT / "backend/app/services/studio/resources/NOTICE.md",
        ),
        ("IDTA Submodel Editor · MPL 2.0", ROOT / "LICENSE.txt"),
        ("Earlier MIT material", ROOT / "LICENSES/MIT.txt"),
        ("Inter", ROOT / "frontend/public/studio-assets/Inter-LICENSE.txt"),
        ("React", ROOT / "frontend/node_modules/react/LICENSE"),
        ("React DOM", ROOT / "frontend/node_modules/react-dom/LICENSE"),
        ("Scheduler", ROOT / "frontend/node_modules/scheduler/LICENSE"),
        ("CPython", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"),
    ):
        parts.extend([title, path.read_text()])
    for dist in sorted(
        importlib.metadata.distributions(), key=lambda d: d.name.lower()
    ):
        parts.append(f"{dist.name} {dist.version}")
        for path in sorted(dist.files or [], key=str):
            if not re.search(
                r"\.dist-info/(?:licenses/.*|(?:license|notice|copying).*?)$",
                str(path),
                re.I,
            ):
                continue
            if (
                path.suffix in (".pdf", ".png", ".gz")
                or dist.locate_file(path).stat().st_size > 4_000_000
            ):
                continue
            parts.extend(
                [path.name, dist.locate_file(path).read_text(errors="replace")]
            )
    Path(sys.argv[1]).write_text("\n\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    main()
