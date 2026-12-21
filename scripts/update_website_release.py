"""Regenerate website/releases.js from VERSION + release/SHA256SUMS.txt.

Run after `scripts/build_windows.ps1` so the download page always shows the
real file names, sizes and SHA-256 of the latest local build:

    python scripts/update_website_release.py [--date 2026-12-08]

The generated `releases.js` is the offline fallback used by the website when
GitHub Releases is unreachable (or before `githubOwner` is configured).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASE_DIR = REPO / "release"
OUT = REPO / "website" / "releases.js"
LATEST_JSON_OUT = REPO / "website" / "latest.json"
GITHUB_REPO = "zzhqqa478850-lang/hearparse"
GITHUB_PAGES_URL = "https://zzhqqa478850-lang.github.io/hearparse"

PLATFORM_PATTERNS = {
    "win": [
        ("setup", re.compile(r"-win-x64-Setup\.exe$", re.I)),
        ("portable", re.compile(r"-win-x64-portable\.zip$", re.I)),
    ],
    "mac": [
        ("dmg", re.compile(r"-mac(os)?-(universal|arm64|x64)\.dmg$", re.I)),
    ],
    "linux": [
        ("appimage", re.compile(r"-linux-x(64|86_64)\.AppImage$", re.I)),
        ("deb", re.compile(r"-linux-(amd64|x64)\.deb$", re.I)),
    ],
}

PLATFORM_META = {
    "win": ("Windows", "Windows 10 1809+ / Windows 11 · x64"),
    "mac": ("macOS", "Apple 芯片与 Intel · 后续规划中"),
    "linux": ("Linux", "x64 · AppImage / deb · 规划中"),
}


def read_sums() -> dict[str, str]:
    sums: dict[str, str] = {}
    f = RELEASE_DIR / "SHA256SUMS.txt"
    if not f.is_file():
        return sums
    for line in f.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            sums[parts[-1].lstrip("*")] = parts[0].lower()
    return sums


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=_dt.date.today().isoformat())
    ap.add_argument("--notes", default="")
    args = ap.parse_args()

    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    sums = read_sums()
    platforms: dict[str, dict] = {}
    for key, patterns in PLATFORM_PATTERNS.items():
        label, req = PLATFORM_META[key]
        assets = []
        for kind, rx in patterns:
            for f in sorted(RELEASE_DIR.glob(f"HearParse-{version}-*")):
                if rx.search(f.name):
                    assets.append(
                        {
                            "kind": kind,
                            "name": f.name,
                            "size": f.stat().st_size,
                            "sha256": sums.get(f.name, ""),
                            "url": f"../release/{f.name}",
                        }
                    )
        entry = {"status": "available" if assets else "planned", "label": label, "requirement": req}
        if assets:
            entry["assets"] = assets
        platforms[key] = entry

    data = {
        "schema": 1,
        "latest": {
            "version": version,
            "date": args.date,
            "notes": args.notes or f"听析 HearParse v{version}",
            "platforms": platforms,
        },
    }
    body = json.dumps(data, ensure_ascii=False, indent=2)
    OUT.write_text(
        "/* 自动生成：python scripts/update_website_release.py —— 请勿手改。\n"
        " * 官网离线兜底版本信息（GitHub Releases 不可达或未配置 githubOwner 时使用）。 */\n"
        f"window.HEARPARSE_RELEASE = {body};\n",
        encoding="utf-8",
    )
    latest_manifest = {
        "schema": 1,
        "version": version,
        "tag": f"v{version}",
        "release_name": f"听析 HearParse v{version}",
        "published_at": args.date,
        "notes": args.notes or f"听析 HearParse v{version}",
        "release_url": f"https://github.com/{GITHUB_REPO}/releases/tag/v{version}",
        "website_url": f"{GITHUB_PAGES_URL}/#download",
    }
    LATEST_JSON_OUT.write_text(
        json.dumps(latest_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    avail = [k for k, v in platforms.items() if v["status"] == "available"]
    print(f"wrote {OUT} and {LATEST_JSON_OUT} (v{version}, available: {', '.join(avail) or 'none'})")
    for k in avail:
        for a in platforms[k]["assets"]:
            print(f"  {a['name']}  {a['size']:,} B  sha256={a['sha256'][:16]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
