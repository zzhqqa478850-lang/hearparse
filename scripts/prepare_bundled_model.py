"""Stage pre-bundled offline ASR model weights into `bundled_models/<key>/`.

Used by desktop build pipelines (and local PyInstaller builds) so `HearParse.exe`
ships with `SenseVoice-Small` (~226 MB) offline out of the box.

Usage:
    python scripts/prepare_bundled_model.py --check
    python scripts/prepare_bundled_model.py --model sensevoice
    python scripts/prepare_bundled_model.py --model sensevoice --no-mirror
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_XET"] = "1"

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.asr_engine import LOCAL_MODELS, SILERO_VAD_META  # noqa: E402

STAGEABLE_MODELS: dict[str, dict] = {
    **LOCAL_MODELS,
    "silero_vad": SILERO_VAD_META,
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_cached_snapshot(repo_id: str, required_files: list[str]) -> Path | None:
    try:
        from huggingface_hub import snapshot_download

        d = Path(
            snapshot_download(
                repo_id=repo_id,
                allow_patterns=required_files,
                local_files_only=True,
            )
        )
        if all((d / f).is_file() and (d / f).stat().st_size > 0 for f in required_files):
            return d
    except Exception:
        pass
    return None


def _stage_one(model_key: str, output_root: Path, *, no_mirror: bool, check_only: bool) -> int:
    meta = STAGEABLE_MODELS[model_key]
    req_files: list[str] = list(meta["allow_patterns"])
    target_dir = output_root / model_key

    bundled_ok = all((target_dir / f).is_file() and (target_dir / f).stat().st_size > 0 for f in req_files)
    cached_dir = _find_cached_snapshot(meta["repo_id"], req_files)

    if check_only:
        print(f"model: {model_key} ({meta['label']}, ~{meta['est_mb']} MB)")
        print(f"bundled_dir: {target_dir} -> {'READY' if bundled_ok else 'NOT STAGED'}")
        print(f"hf_cache:    {cached_dir if cached_dir else 'NOT CACHED'}")
        if bundled_ok:
            for f in req_files:
                p = target_dir / f
                print(f"  bundled {f}: {p.stat().st_size:,} B")
        elif cached_dir:
            for f in req_files:
                p = cached_dir / f
                print(f"  cached  {f}: {p.stat().st_size:,} B")
        return 0

    if bundled_ok:
        print(f"Already staged: {target_dir}")
        for f in req_files:
            p = target_dir / f
            print(f"  {f}: {p.stat().st_size:,} B  sha256={_sha256(p)[:16]}...")
        return 0

    src_dir = cached_dir
    if src_dir is None:
        from huggingface_hub import snapshot_download

        endpoint = None if no_mirror else "https://hf-mirror.com"
        print(f"Downloading {meta['label']} ({meta['repo_id']}) via {endpoint or 'huggingface.co'}...")
        src_dir = Path(
            snapshot_download(
                repo_id=meta["repo_id"],
                allow_patterns=req_files,
                endpoint=endpoint,
            )
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    for f in req_files:
        src = (src_dir / f).resolve()
        dst = target_dir / f
        print(f"Copying {f} ({src.stat().st_size / (1024 * 1024):.2f} MB) -> {dst}")
        shutil.copy2(src, dst)
        total_bytes += dst.stat().st_size
        print(f"  sha256={_sha256(dst)[:16]}...")

    print(f"OK: staged {model_key} ({total_bytes / (1024 * 1024):.2f} MB) in {target_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage offline ASR/VAD models for packaging")
    parser.add_argument("--model", default="sensevoice", choices=[*sorted(STAGEABLE_MODELS.keys()), "all"])
    parser.add_argument("--output", default=str(REPO_ROOT / "bundled_models"))
    parser.add_argument("--no-mirror", action="store_true", help="Download from huggingface.co directly")
    parser.add_argument("--check", action="store_true", help="Only report bundled/cached status without copying")
    args = parser.parse_args()

    output_root = Path(args.output).resolve()
    targets = ["sensevoice", "silero_vad"] if args.model == "all" else [args.model]
    for key in targets:
        rc = _stage_one(key, output_root, no_mirror=args.no_mirror, check_only=args.check)
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
