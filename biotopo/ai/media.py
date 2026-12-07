"""Reference media manager for BioTopo Studio AI vision workflows.

Supports user-uploaded reference photos (png, jpg, jpeg, webp, bmp) and videos
(mp4, webm, mov, avi, mkv, gif) in `workspace_dir / "ai_references"`.
Extracts normalized keyframes and encodes images to Base64 for multi-modal
vision models (Gemini, Claude, GPT-4o, Ollama Vision / Qwen2-VL / LLaVA).
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from PIL import Image, ImageOps, ImageSequence
import imageio
from pydantic import BaseModel, Field

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi", ".mkv", ".gif"}


class ReferenceMediaItem(BaseModel):
    """Metadata for an uploaded reference image or video."""

    id: str = Field(description="Unique reference identifier (e.g. timestamp_uuid)")
    filename: str = Field(description="Sanitized original filename")
    media_type: Literal["image", "video"] = Field(description="Type of media: image or video")
    original_path: str = Field(description="Absolute path to the saved original file")
    frame_paths: List[str] = Field(
        default_factory=list,
        description="List of absolute paths to extracted/normalized PNG frames",
    )
    width: int = Field(default=0, description="Width of representative frame [px]")
    height: int = Field(default=0, description="Height of representative frame [px]")
    duration_sec: float = Field(default=0.0, description="Duration in seconds (0.0 for static images)")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 creation timestamp",
    )


def _find_binary(name: str, candidate_paths: Optional[List[str]] = None) -> Optional[str]:
    """Find executable in PATH or standard candidate locations."""
    found = shutil.which(name)
    if found:
        return found
    if candidate_paths:
        for p in candidate_paths:
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None


def get_ffmpeg_binary() -> Optional[str]:
    """Locate ffmpeg binary on host system."""
    env_bin = os.environ.get("BIOTOPO_FFMPEG_BIN", "").strip()
    if env_bin:
        resolved = shutil.which(env_bin) or (env_bin if os.path.isfile(env_bin) and os.access(env_bin, os.X_OK) else None)
        if resolved:
            return resolved
    return _find_binary(
        "ffmpeg",
        [
            str(Path.home() / ".local" / "bin" / "ffmpeg"),
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/usr/bin/ffmpeg",
        ],
    )


def get_ffprobe_binary() -> Optional[str]:
    """Locate ffprobe binary on host system."""
    env_bin = os.environ.get("BIOTOPO_FFPROBE_BIN", "").strip()
    if env_bin:
        resolved = shutil.which(env_bin) or (env_bin if os.path.isfile(env_bin) and os.access(env_bin, os.X_OK) else None)
        if resolved:
            return resolved
    return _find_binary(
        "ffprobe",
        [
            str(Path.home() / ".local" / "bin" / "ffprobe"),
            "/opt/homebrew/bin/ffprobe",
            "/usr/local/bin/ffprobe",
            "/usr/bin/ffprobe",
        ],
    )


def _is_animated_gif(raw_bytes: bytes) -> bool:
    """Check if raw GIF bytes contain multiple animated frames."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            return bool(getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1)
    except Exception:
        return False


def _probe_video_info(path: Path) -> Tuple[float, int, int]:
    """Probe video duration (sec), width, and height using ffprobe, imageio, or PIL."""
    duration = 0.0
    width = 0
    height = 0

    # 1. Animated GIF fast inspection via PIL
    if path.suffix.lower() == ".gif":
        try:
            with Image.open(path) as im:
                width, height = im.size
                durations_ms = [f.info.get("duration", 100) for f in ImageSequence.Iterator(im)]
                duration = sum(durations_ms) / 1000.0 if durations_ms else 0.0
                return duration, width, height
        except Exception:
            pass

    # 2. Probe with ffprobe if available
    ffprobe = get_ffprobe_binary()
    if ffprobe:
        try:
            res = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-show_entries", "format=duration:stream=width,height,duration",
                    "-of", "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode == 0:
                data = json.loads(res.stdout)
                fmt = data.get("format", {})
                if "duration" in fmt:
                    try:
                        duration = float(fmt["duration"])
                    except (ValueError, TypeError):
                        pass
                streams = data.get("streams", [])
                for st in streams:
                    w = st.get("width")
                    h = st.get("height")
                    if w and h:
                        width = int(w)
                        height = int(h)
                    if duration <= 0.0 and "duration" in st:
                        try:
                            duration = float(st["duration"])
                        except (ValueError, TypeError):
                            pass
                    if width > 0 and height > 0 and duration > 0.0:
                        break
                if width > 0 and height > 0:
                    return duration, width, height
        except Exception:
            pass

    # 3. Fallback to imageio metadata
    try:
        reader = imageio.get_reader(str(path))
        meta = reader.get_meta_data()
        duration = float(meta.get("duration", 0.0))
        size = meta.get("size", (0, 0))
        if len(size) >= 2:
            width, height = int(size[0]), int(size[1])
        if duration <= 0.0:
            try:
                fps = float(meta.get("fps", 25.0))
                n_frames = reader.count_frames()
                if fps > 0 and n_frames > 0:
                    duration = float(n_frames / fps)
            except Exception:
                pass
        reader.close()
    except Exception:
        pass

    return duration, width, height


def _extract_gif_frames(path: Path, item_dir: Path, max_frames: int, max_dim: int) -> List[str]:
    """Extract evenly spaced frames from an animated GIF using PIL."""
    extracted: List[str] = []
    with Image.open(path) as im:
        total_frames = getattr(im, "n_frames", 1)
        k = max(1, min(max_frames, total_frames))
        if k == 1:
            indices = [total_frames // 2]
        else:
            indices = [int(round(i * (total_frames - 1) / (k - 1))) for i in range(k)]

        for out_idx, frame_idx in enumerate(indices):
            im.seek(frame_idx)
            frame_img = im.copy()
            frame_img = ImageOps.exif_transpose(frame_img)
            if max(frame_img.width, frame_img.height) > max_dim:
                frame_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            frame_img = frame_img.convert("RGB")
            out_file = item_dir / f"frame_{out_idx:02d}.png"
            frame_img.save(out_file, format="PNG", optimize=True)
            extracted.append(str(out_file.resolve()))
    return extracted


def _extract_video_frames_ffmpeg(
    path: Path,
    item_dir: Path,
    duration: float,
    max_frames: int,
    max_dim: int,
) -> List[str]:
    """Extract evenly spaced keyframes using ffmpeg, resized with PIL."""
    ffmpeg = get_ffmpeg_binary()
    if not ffmpeg:
        return []

    k = max(1, min(max_frames, 16))
    if duration > 0.05:
        if k == 1:
            timestamps = [duration * 0.5]
        else:
            timestamps = [duration * (i + 0.5) / k for i in range(k)]
    else:
        timestamps = [0.0]

    extracted: List[str] = []
    for idx, ts in enumerate(timestamps):
        tmp_frame = item_dir / f"_tmp_{idx:02d}.png"
        cmd = [
            ffmpeg,
            "-ss", f"{ts:.3f}",
            "-i", str(path),
            "-frames:v", "1",
            "-y",
            str(tmp_frame),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=12)
            if res.returncode == 0 and tmp_frame.is_file():
                with Image.open(tmp_frame) as fim:
                    fim = ImageOps.exif_transpose(fim)
                    if max(fim.width, fim.height) > max_dim:
                        fim.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    fim = fim.convert("RGB")
                    final_frame = item_dir / f"frame_{idx:02d}.png"
                    fim.save(final_frame, format="PNG", optimize=True)
                    extracted.append(str(final_frame.resolve()))
                tmp_frame.unlink(missing_ok=True)
        except Exception:
            if tmp_frame.is_file():
                tmp_frame.unlink(missing_ok=True)

    return extracted


def _extract_video_frames_imageio(path: Path, item_dir: Path, max_frames: int, max_dim: int) -> List[str]:
    """Fallback frame extraction from video using imageio."""
    extracted: List[str] = []
    try:
        reader = imageio.get_reader(str(path))
        frames_cache = []
        for i, frame in enumerate(reader):
            frames_cache.append(frame)
            if len(frames_cache) >= 400:  # Protect against memory blowup on long video
                break
        reader.close()

        if not frames_cache:
            return []

        total = len(frames_cache)
        k = max(1, min(max_frames, total))
        if k == 1:
            indices = [total // 2]
        else:
            indices = [int(round(i * (total - 1) / (k - 1))) for i in range(k)]

        for out_idx, idx in enumerate(indices):
            raw_frame = frames_cache[idx]
            fim = Image.fromarray(raw_frame)
            fim = ImageOps.exif_transpose(fim)
            if max(fim.width, fim.height) > max_dim:
                fim.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            fim = fim.convert("RGB")
            final_frame = item_dir / f"frame_{out_idx:02d}.png"
            fim.save(final_frame, format="PNG", optimize=True)
            extracted.append(str(final_frame.resolve()))
    except Exception:
        pass
    return extracted


def _to_rgb_white_bg(im: Image.Image) -> Image.Image:
    """Normalize any PIL image mode (RGBA/LA/palette transparency/L) to RGB over white background."""
    if im.mode == "RGB":
        return im
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        im_rgba = im.convert("RGBA")
        bg.paste(im_rgba, mask=im_rgba.split()[3])
        return bg
    return im.convert("RGB")


def process_uploaded_reference(
    filename: str,
    raw_bytes: bytes,
    refs_root: Path,
    max_dim: int = 1024,
    max_video_frames: int = 4,
) -> Dict[str, Any]:
    """Process an uploaded reference image or video file.

    Saves upload safely under `refs_root / <timestamp_uuid>/`.
    - Images: normalized to RGB PNG resized proportionally if max(w, h) > max_dim.
    - Videos / GIFs: extracts up to max_video_frames evenly distributed frames.
    Saves metadata to `meta.json` and returns serializable dict.
    """
    if not raw_bytes:
        raise ValueError("Upload payload is empty.")

    raw_leaf = str(filename or "").replace("\\", "/").rstrip("/")
    leaf_name = Path(raw_leaf).name if raw_leaf else ""
    if leaf_name in ("", ".", ".."):
        raise ValueError("Invalid reference filename.")
    safe_name = re.sub(r"[^\w.\-]", "_", leaf_name)
    if not safe_name or safe_name.strip(".") == "":
        raise ValueError("Invalid reference filename.")

    refs_root = Path(refs_root)
    refs_root.mkdir(parents=True, exist_ok=True)

    # Generate timestamped UUID folder
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    item_id = f"{timestamp_str}_{uuid.uuid4().hex[:8]}"
    item_dir = refs_root / item_id
    item_dir.mkdir(parents=True, exist_ok=True)

    try:
        suffix = Path(safe_name).suffix.lower()
        original_path = item_dir / safe_name
        original_path.write_bytes(raw_bytes)

        # Classify media
        is_gif = (suffix == ".gif")
        is_anim_gif = is_gif and _is_animated_gif(raw_bytes)

        if suffix in IMAGE_EXTENSIONS or (is_gif and not is_anim_gif):
            media_type: Literal["image", "video"] = "image"
            # Process image with PIL
            try:
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    im = ImageOps.exif_transpose(im)
                    w_orig, h_orig = im.size
                    if max(w_orig, h_orig) > max_dim:
                        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

                    im = _to_rgb_white_bg(im)

                    frame_file = item_dir / "frame_00.png"
                    im.save(frame_file, format="PNG", optimize=True)
                    frame_paths = [str(frame_file.resolve())]
                    width, height = im.size
                    duration_sec = 0.0
            except Exception as exc:
                raise ValueError(f"Invalid or corrupt image file '{safe_name}': {exc}") from exc

        elif suffix in VIDEO_EXTENSIONS or is_anim_gif:
            media_type = "video"
            duration_sec, probed_w, probed_h = _probe_video_info(original_path)

            frame_paths: List[str] = []
            if is_anim_gif:
                frame_paths = _extract_gif_frames(original_path, item_dir, max_video_frames, max_dim)

            if not frame_paths:
                frame_paths = _extract_video_frames_ffmpeg(
                    original_path, item_dir, duration_sec, max_video_frames, max_dim
                )

            if not frame_paths:
                frame_paths = _extract_video_frames_imageio(
                    original_path, item_dir, max_video_frames, max_dim
                )

            if not frame_paths:
                raise RuntimeError(f"Could not extract video keyframes from '{safe_name}'.")

            # Determine frame dimensions from first extracted frame
            with Image.open(frame_paths[0]) as f0:
                width, height = f0.size
        else:
            # Fallback attempt to open as PIL image
            try:
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    media_type = "image"
                    im = ImageOps.exif_transpose(im)
                    if max(im.width, im.height) > max_dim:
                        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    im = _to_rgb_white_bg(im)
                    frame_file = item_dir / "frame_00.png"
                    im.save(frame_file, format="PNG", optimize=True)
                    frame_paths = [str(frame_file.resolve())]
                    width, height = im.size
                    duration_sec = 0.0
            except Exception as exc:
                raise ValueError(f"Unsupported media format '{suffix}' for file '{safe_name}': {exc}") from exc

        item = ReferenceMediaItem(
            id=item_id,
            filename=safe_name,
            media_type=media_type,
            original_path=str(original_path.resolve()),
            frame_paths=frame_paths,
            width=width,
            height=height,
            duration_sec=round(duration_sec, 2),
        )

        meta_file = item_dir / "meta.json"
        meta_file.write_text(json.dumps(item.model_dump(), indent=2), encoding="utf-8")
        return item.model_dump()
    except Exception:
        shutil.rmtree(item_dir, ignore_errors=True)
        raise


def encode_images_base64(
    image_paths: List[str],
    max_images: int = 4,
    max_dim: int = 896,
) -> List[Dict[str, str]]:
    """Encode up to max_images image files into Base64 PNGs for Vision AI APIs.

    Returns list of dicts:
    [
        {"path": "/abs/path.png", "mime_type": "image/png", "base64": "<b64_string>"}
    ]
    """
    encoded: List[Dict[str, str]] = []
    selected = image_paths[:max(1, max_images)]

    for p in selected:
        path_obj = Path(p)
        if not path_obj.is_file():
            continue
        try:
            with Image.open(path_obj) as im:
                im = ImageOps.exif_transpose(im)
                w, h = im.size
                if max(w, h) > max_dim:
                    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

                im = _to_rgb_white_bg(im)

                bio = io.BytesIO()
                im.save(bio, format="PNG", optimize=True)
                b64_str = base64.b64encode(bio.getvalue()).decode("ascii")
                encoded.append(
                    {
                        "path": str(path_obj.resolve()),
                        "mime_type": "image/png",
                        "base64": b64_str,
                    }
                )
        except Exception:
            continue

    return encoded


def list_recent_references(refs_root: Path, limit: int = 20) -> List[Dict[str, Any]]:
    """List recently processed references from refs_root, newest first."""
    refs_root_res = Path(refs_root).resolve()
    if not refs_root_res.is_dir():
        return []

    items: List[Dict[str, Any]] = []
    for item_dir in refs_root_res.iterdir():
        try:
            item_res = item_dir.resolve()
        except Exception:
            continue
        if not item_res.is_dir() or not item_res.is_relative_to(refs_root_res) or item_res == refs_root_res:
            continue
        meta_file = item_res / "meta.json"
        if meta_file.is_file():
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "id" in data:
                    raw_frames = data.get("frame_paths")
                    if isinstance(raw_frames, list):
                        safe_frames = []
                        for fp in raw_frames:
                            try:
                                fp_res = Path(fp).resolve()
                                if fp_res.is_file() and fp_res.is_relative_to(refs_root_res):
                                    safe_frames.append(str(fp_res))
                            except Exception:
                                continue
                        data["frame_paths"] = safe_frames
                    items.append(data)
            except Exception:
                continue

    items.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)
    return items[:max(1, limit)]


def resolve_reference_paths(
    ref_ids: List[str],
    refs_root: Path,
    allow_direct_paths: bool = False,
) -> List[str]:
    """Resolve a list of reference IDs (or direct paths if explicitly enabled) into readable frame paths."""
    refs_root_res = Path(refs_root).resolve()
    resolved: List[str] = []
    seen = set()

    def _safe_frame_under_root(fp: Any) -> Optional[str]:
        try:
            fp_res = Path(str(fp)).resolve()
        except Exception:
            return None
        if not fp_res.is_file() or not fp_res.is_relative_to(refs_root_res):
            return None
        return str(fp_res)

    def _collect_from_dir(folder: Path) -> bool:
        meta_file = folder / "meta.json"
        if meta_file.is_file():
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = None
            if isinstance(data, dict):
                for fp in data.get("frame_paths", []):
                    try:
                        fp_res = Path(str(fp)).resolve()
                    except Exception as exc:
                        raise ValueError(f"Invalid frame path in reference metadata: {fp}") from exc
                    if not fp_res.is_relative_to(refs_root_res):
                        raise ValueError(f"Reference metadata frame_paths escapes refs_root: {fp}")
                    if fp_res.is_file():
                        s_fp = str(fp_res)
                        if s_fp not in seen:
                            seen.add(s_fp)
                            resolved.append(s_fp)
                return True
        for png_file in sorted(folder.glob("frame_*.png")):
            safe_fp = _safe_frame_under_root(png_file)
            if safe_fp and safe_fp not in seen:
                seen.add(safe_fp)
                resolved.append(safe_fp)
        return bool(resolved)

    for ref_id in ref_ids:
        ref_clean = str(ref_id).strip()
        if not ref_clean:
            continue

        # Direct filesystem paths are disabled by default to prevent arbitrary local file read via HTTP
        if allow_direct_paths:
            direct_path = Path(ref_clean)
            if direct_path.is_file() and direct_path.suffix.lower() in (IMAGE_EXTENSIONS | {".png"}):
                p_str = str(direct_path.resolve())
                if p_str not in seen:
                    seen.add(p_str)
                    resolved.append(p_str)
                continue

        # Reject path separators or parent traversal tokens in folder IDs
        if ref_clean in (".", "..") or "/" in ref_clean or "\\" in ref_clean or "\x00" in ref_clean or ".." in ref_clean:
            raise ValueError(f"Invalid reference ID (path traversal rejected): {ref_clean}")

        # Exact match inside refs_root
        try:
            target_dir = (refs_root_res / ref_clean).resolve()
        except Exception as exc:
            raise ValueError(f"Invalid reference ID: {ref_clean}") from exc
        if not target_dir.is_relative_to(refs_root_res) or target_dir == refs_root_res:
            raise ValueError(f"Reference ID escapes refs_root: {ref_clean}")
        if target_dir.is_dir():
            _collect_from_dir(target_dir)
            continue

        # Search matching directories by prefix or id strictly under refs_root
        if refs_root_res.is_dir():
            for sub in refs_root_res.iterdir():
                try:
                    sub_res = sub.resolve()
                except Exception:
                    continue
                if (
                    not sub_res.is_dir()
                    or not sub_res.is_relative_to(refs_root_res)
                    or sub_res == refs_root_res
                ):
                    continue
                if sub_res.name.startswith(ref_clean) or ref_clean in sub_res.name:
                    if _collect_from_dir(sub_res):
                        break

    return resolved
