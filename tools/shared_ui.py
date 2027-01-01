"""Copy the interface files that both pages share from babel/frontend to live-ui."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "babel/frontend"
COPY = "live-ui"
SHARED = (
    "src/app.css",
    "src/favicon.svg",
    "src/fonts.css",
    "src/rail.css",
    "src/results.css",
    "src/app/keys.ts",
    "src/app/router.tsx",
    "src/app/toast.ts",
    "src/library/client-id.ts",
    "src/library/clipboard.ts",
    "src/library/copies.ts",
    "src/library/copy.ts",
    "src/library/csrf.ts",
    "src/library/echo.ts",
    "src/library/found-name.ts",
    "src/library/found.ts",
    "src/library/jobs.ts",
    "src/library/live-adapter.ts",
    "src/library/live-api.ts",
    "src/library/live-copy.ts",
    "src/library/live-types.ts",
    "src/library/names.ts",
    "src/library/page-cache.ts",
    "src/library/page-size.ts",
    "src/library/paging.ts",
    "src/library/people.ts",
    "src/library/proquest.ts",
    "src/library/search-address.ts",
    "src/library/section-filter.ts",
    "src/library/section-spy.ts",
    "src/library/size.ts",
    "src/library/time.ts",
    "src/library/types.ts",
    "src/library/useHandoff.ts",
    "src/library/useLibrary.ts",
    "src/library/useLiveZ.ts",
    "src/library/useManyCopies.ts",
    "src/library/useProQuest.ts",
    "src/library/useSections.ts",
    "src/ui/ActionButton.tsx",
    "src/ui/ConfirmDialog.tsx",
    "src/ui/Downloads.tsx",
    "src/ui/FoundActions.tsx",
    "src/ui/GlassField.tsx",
    "src/ui/GlassStart.tsx",
    "src/ui/GlassStrip.tsx",
    "src/ui/glass-line.ts",
    "src/ui/glass-start.ts",
    "src/ui/HereChip.tsx",
    "src/ui/Hit.tsx",
    "src/ui/icons.tsx",
    "src/ui/LensTabs.tsx",
    "src/ui/ListPager.tsx",
    "src/ui/LiveControls.tsx",
    "src/ui/LiveZ.tsx",
    "src/ui/ManyCopies.tsx",
    "src/ui/MoreMenu.tsx",
    "src/ui/once-seen.ts",
    "src/ui/parts.css",
    "src/ui/parts.tsx",
    "src/ui/ProQuest.tsx",
    "src/ui/Results.tsx",
    "src/ui/SearchArea.tsx",
    "src/ui/SearchScreen.tsx",
    "src/ui/section-look.tsx",
    "src/ui/SectionFilter.tsx",
    "src/ui/SectionHead.tsx",
    "src/ui/SectionRail.tsx",
    "src/ui/SourceOrb.tsx",
    "src/ui/tones.ts",
    "src/ui/use-wide.ts",
    "vite.config.ts",
)


def text(path: Path) -> bytes | None:
    return path.read_bytes().replace(b"\r\n", b"\n") if path.is_file() else None


def different(root: Path = ROOT) -> list[str]:
    return [name for name in SHARED if text(root / COPY / name) != text(root / SOURCE / name)]


def copy(names: list[str], root: Path = ROOT) -> None:
    for name in names:
        target = root / COPY / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / SOURCE / name).read_bytes())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="list the files that differ and change nothing")
    args = parser.parse_args(argv)
    names = different()
    if not args.check:
        copy(names)
    print("\n".join(names) or "Both pages share the same files.")
    return 1 if args.check and names else 0


if __name__ == "__main__":
    sys.exit(main())
