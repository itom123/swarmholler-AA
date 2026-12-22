#!/usr/bin/env python3
"""Organize loose downloaded media and the EPUB after archive extraction."""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import shutil
import sys


ROOT = Path(r"I:\Downloads")
MANIFEST_DIR = ROOT / "00_Manifests"

MEDIA = ROOT / "Media" / "The Reading Room - Recordings"
ENT = MEDIA / "Entanglement Research Lab"
LECTURES = MEDIA / "Lectures and Talks"
HICCUPS = MEDIA / "Hiccups"

# Explicit mapping: source filename -> organized relative destination.
LOOSE_MAP: dict[str, str] = {
    "Benjamin Bratton 3 July 2024-004.MOV":
        "Media/The Reading Room - Recordings/Lectures and Talks/Benjamin Bratton - 3 July 2024.MOV",
    "DeepFakes by AHNJILI-002.MOV":
        "Media/The Reading Room - Recordings/Lectures and Talks/DeepFakes by AHNJILI.MOV",
    "Copy of Johnny Golding, The Courage to Matter Lecture Urgency of the Arts-001(1)-010.mp4":
        "Media/The Reading Room - Recordings/Lectures and Talks/Johnny Golding - The Courage to Matter Lecture (Urgency of the Arts).mp4",
    "Copy of Johnny Golding, The Courage to Matter Lecture Urgency of the Arts-001-011.mp4":
        "Archives/Verified Duplicate Sources/Copy of Johnny Golding, The Courage to Matter Lecture Urgency of the Arts-001-011.mp4",
    "SoAH Johnny Golding 09-10-19-003.mp4":
        "Media/The Reading Room - Recordings/Lectures and Talks/SoAH Johnny Golding - 09-10-19.mp4",
    "Grasping the Liquid-018.mp4":
        "Media/The Reading Room - Recordings/Lectures and Talks/Grasping the Liquid.mp4",
    "hiccups_default (1)-017.mp4":
        "Media/The Reading Room - Recordings/Hiccups/Hiccups - 2021-04-02.mp4",
    "Entanglement Research Lab_9 Dec 2023 (3)-019.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement Research Lab - 2023-12-09.mp4",
    "Entanglement Research Lab_19 Oct 2023-020.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement Research Lab - 2023-10-19.mp4",
    "ENTANGLEMENT (1)-021.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - 2021-05-27.mp4",
    "Entanglement_ Just Gaming - SoAH Reserach Presents 25.06.20_default_ddd1e422-022.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - Just Gaming - SoAH Research Presents - 25.06.20.mp4",
    "Entanglement - The Wake pt 3 of 3 - 07-02-22-026.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - The Wake pt 3 of 3 - 07-02-22.mp4",
    "Entanglement - General Simondon - Jan week1 et al-027.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - General Simondon - Jan week1 et al.mp4",
    "Entanglement - PHD research_default-028.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD research.mp4",
    "Entanglement - 07-02-23 Lucretius - Emergence research-029.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - 07-02-23 Lucretius - Emergence research.mp4",
    "Entanglement - 21-02-2023 PHD research-030.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - 21-02-2023 PHD research.mp4",
    "Entanglement - PHD 1st one of 2023 Research lab_default (9)-032.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD 1st one of 2023 Research lab (9).mp4",
    "Entanglement - PHD Research lab_default (8)-033.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (8).mp4",
    "Entanglement - PHD Research lab_default (7)-034.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (7).mp4",
    "Entanglement - PHD Research lab_default (5)-035.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (5).mp4",
    "Entanglement - PHD Research lab_default (6)-036.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (6).mp4",
    "Entanglement - PHD Research lab_default (3)-037.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (3).mp4",
    "Entanglement - PHD Research lab_default (2)-038.mp4":
        "Media/The Reading Room - Recordings/Entanglement Research Lab/Entanglement - PHD Research lab (2).mp4",
    "Unconfirmed 130013.crdownload":
        "Needs Review/Incomplete downloads/Unconfirmed 130013.crdownload",
    "Zotero for Genealogy Harnessing the Power of Your Research (Donna Cox Baker).epub":
        "Academic Library/Books and articles/Zotero for Genealogy Harnessing the Power of Your Research (Donna Cox Baker).epub",
    "Claude AI Bible The Complete Guide to Mastering Claude, Claude Code, Claude Cowork, MCP, AI Agents, Automation  Advanced… (Stephen Clear).epub":
        "Academic Library/Books and articles/Claude AI Bible The Complete Guide to Mastering Claude, Claude Code, Claude Cowork, MCP, AI Agents, Automation  Advanced… (Stephen Clear).epub",
}


def run() -> None:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for original, dest_rel in LOOSE_MAP.items():
        src = ROOT / original
        dst = ROOT / Path(dest_rel)
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                raise FileExistsError(f"destination already exists: {dst}")
            st = src.stat()
            shutil.move(str(src), str(dst))
            rows.append([str(src), str(dst), st.st_size, st.st_mtime])
            print(f"MOVED {original} -> {dest_rel}")
        elif dst.exists():
            rows.append([str(src), str(dst), dst.stat().st_size, dst.stat().st_mtime])
            print(f"PRESENT {dest_rel}")
        else:
            raise FileNotFoundError(f"source missing and destination absent: {original}")
    path = MANIFEST_DIR / "stage2_loose_moves.csv"
    if not path.exists():
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["original_path", "organized_path", "bytes", "mtime_epoch"])
            w.writerows(rows)
    remaining = sorted(p.name for p in ROOT.iterdir() if p.is_file())
    print("ROOT_FILES_REMAINING", remaining)
    if remaining:
        sys.exit(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["run"])
    ap.parse_args()
    run()


if __name__ == "__main__":
    main()
