#!/usr/bin/env python3
"""
Capture Raspberry Pi camera video, run MediaPipe Pose Landmarker, and persist results.

This script follows the pose landmarker workflow shown in the official MediaPipe samples
(see https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/pose_landmarker/ios)
but adapts it for a Raspberry Pi command-line environment.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

POSE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MODELS_DIR = Path("models")
DEFAULT_MODEL_PATH = MODELS_DIR / "pose_landmarker_lite.task"
CAPTURE_DIR = Path("captures")


@dataclass
class Landmark:
    x: float
    y: float
    z: float


@dataclass
class FrameResult:
    frame_index: int
    timestamp_ms: int
    landmarks: List[Landmark]


def ensure_directories() -> None:
    """Create folders for models and capture artifacts."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    CAPTURE_DIR.mkdir(parents=True, exist_ok=True)


def download_pose_model(model_path: Path = DEFAULT_MODEL_PATH) -> None:
    """Download the MediaPipe pose landmarker model if needed."""
    if model_path.exists():
        return

    import urllib.request

    print(f"Downloading pose model to {model_path} ...")
    with urllib.request.urlopen(POSE_MODEL_URL) as response:
        data = response.read()
    model_path.write_bytes(data)
    print("Model download complete")


def record_video(
    output_path: Path,
    duration_s: int,
    width: int,
    height: int,
    framerate: int,
) -> None:
    """Record video using rpicam-vid or libcamera-vid."""
    print(f"Recording {duration_s}s of video to {output_path} ...")
    
    # Try rpicam-vid first (newer systems), then libcamera-vid (older systems)
    import shutil
    camera_vid = shutil.which("rpicam-vid") or shutil.which("libcamera-vid")
    if not camera_vid:
        raise RuntimeError(
            "Video recording command not found. Install libcamera-apps via "
            "`sudo apt install -y libcamera-apps`."
        )
    
    cmd = [
        camera_vid,
        "-t",
        str(duration_s * 1000),
        "--width",
        str(width),
        "--height",
        str(height),
        "--framerate",
        str(framerate),
        "-o",
        str(output_path),
    ]
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError as err:
        raise RuntimeError(
            f"{camera_vid} not found. Install libcamera-apps via "
            "`sudo apt install -y libcamera-apps`."
        ) from err
    print("Recording finished")


def build_landmarker(model_path: Path) -> vision.PoseLandmarker:
    """Create the MediaPipe PoseLandmarker."""
    base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
    options = vision.PoseLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.6,
        min_pose_presence_confidence=0.6,
        min_tracking_confidence=0.6,
    )
    return vision.PoseLandmarker.create_from_options(options)


def run_pose_landmarker(
    video_path: Path,
    results_path: Path,
    model_path: Path = DEFAULT_MODEL_PATH,
    max_frames: Optional[int] = None,
) -> None:
    """Run MediaPipe Pose Landmarker on a recorded video."""
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    download_pose_model(model_path)

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frame_ms_increment = 1000.0 / fps

    results: List[FrameResult] = []
    frame_index = 0
    timestamp_ms = 0.0

    with build_landmarker(model_path) as landmarker:
        print("Running pose inference ...")
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=rgb_frame,
            )

            landmarker_result = landmarker.detect_for_video(
                mp_image, int(timestamp_ms)
            )

            frame_landmarks: List[Landmark] = []
            if landmarker_result.pose_landmarks:
                for lm in landmarker_result.pose_landmarks[0]:
                    frame_landmarks.append(Landmark(x=lm.x, y=lm.y, z=lm.z))

            results.append(
                FrameResult(
                    frame_index=frame_index,
                    timestamp_ms=int(timestamp_ms),
                    landmarks=frame_landmarks,
                )
            )

            frame_index += 1
            timestamp_ms += frame_ms_increment

            if max_frames and frame_index >= max_frames:
                print(f"Stopping early at {frame_index} frames (max_frames hit)")
                break

    cap.release()

    output_payload = {
        "video_path": str(video_path.resolve()),
        "model_path": str(model_path.resolve()),
        "fps": fps,
        "frame_results": [
            {
                "frame_index": fr.frame_index,
                "timestamp_ms": fr.timestamp_ms,
                "landmarks": [asdict(lm) for lm in fr.landmarks],
            }
            for fr in results
        ],
        "generated_at": int(time.time()),
    }

    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(output_payload, indent=2))
    print(f"Pose results saved to {results_path}")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Record Raspberry Pi camera video and run MediaPipe Pose Landmarker."
    )
    parser.add_argument(
        "--record-duration",
        type=int,
        default=5,
        help="Seconds to record before running inference.",
    )
    parser.add_argument(
        "--width", type=int, default=1280, help="Recording width (pixels)."
    )
    parser.add_argument(
        "--height", type=int, default=720, help="Recording height (pixels)."
    )
    parser.add_argument(
        "--framerate", type=int, default=30, help="Recording frame rate."
    )
    parser.add_argument(
        "--sample-name",
        type=str,
        default="session",
        help="Base name for the output video/results (stored in captures/).",
    )
    parser.add_argument(
        "--skip-record",
        action="store_true",
        help="Skip camera capture and only run inference on an existing video.",
    )
    parser.add_argument(
        "--video-path",
        type=Path,
        help="Explicit video path to process (overrides sample-name).",
    )
    parser.add_argument(
        "--results-path",
        type=Path,
        help="Explicit path for JSON results (overrides sample-name).",
    )
    parser.add_argument(
        "--model-path",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help="Path to pose landmarker .task file.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        help="Optional limit of frames to process (useful for quick tests).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)
    ensure_directories()

    video_path = args.video_path or CAPTURE_DIR / f"{args.sample_name}.mp4"
    results_path = args.results_path or CAPTURE_DIR / f"{args.sample_name}_pose.json"

    if not args.skip_record:
        record_video(
            output_path=video_path,
            duration_s=args.record_duration,
            width=args.width,
            height=args.height,
            framerate=args.framerate,
        )
    else:
        print("Skipping recording; running inference on existing video.")

    run_pose_landmarker(
        video_path=video_path,
        results_path=results_path,
        model_path=args.model_path,
        max_frames=args.max_frames,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Interrupted by user")
        sys.exit(1)

