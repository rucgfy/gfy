"""Build or verify the 52-second archive cut."""

import argparse
import subprocess
import wave
from pathlib import Path

import cv2 as cv
import imageio_ffmpeg
import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
BUILD = PROJECT / "build"
ORIGINAL = PROJECT / "万物皆有人-校史篇.mp4"
AUDIO = HERE / "history52.wav"
FPS, FRAMES = 30, 1560
WIDTH, HEIGHT = 1920, 1080
SAMPLES = [
    1.25,
    3.86,
    6.9,
    9.8,
    12.45,
    14.5,
    17.4,
    21.94,
    25.4,
    28.65,
    29.5,
    32.97,
    35.2,
    38.79,
    40.21,
    41.67,
    44.01,
    45.22,
    47.22,
    50.78,
]


def board(frame_at, destination):
    cells = [
        cv.resize(frame_at(t), (384, 216), interpolation=cv.INTER_AREA) for t in SAMPLES
    ]
    image = np.vstack([np.hstack(cells[j : j + 4]) for j in range(0, len(cells), 4)])
    ok, encoded = cv.imencode(".jpg", image, [cv.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise RuntimeError("Cannot encode storyboard")
    destination.write_bytes(encoded.tobytes())
    print(destination)


def validate_audio():
    with wave.open(str(AUDIO), "rb") as source:
        if source.getparams()[:4] != (2, 2, 48000, round(41.6 * 48000)):
            raise ValueError(
                "history52.wav must be 41.6 s of stereo 16-bit PCM at 48 kHz"
            )


def export(frame_at, destination, silent):
    args = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "-",
    ]
    if silent:
        args += ["-an"]
    else:
        validate_audio()
        args += [
            "-i",
            str(AUDIO),
            "-af",
            "asetrate=38400,aresample=48000,volume=-5dB,afade=t=in:d=0.44,afade=t=out:st=50.20:d=1.8",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
        ]
    args += [
        "-c:v",
        "libx264",
        "-threads",
        "6",
        "-preset",
        "veryfast",
        "-crf",
        "15",
        "-pix_fmt",
        "yuv420p",
        "-vf",
        "scale=out_color_matrix=bt709",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
        "-movflags",
        "+faststart",
        str(destination),
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        for index in range(FRAMES):
            proc.stdin.write(frame_at(index / FPS).tobytes())
            if index % 150 == 0:
                print(f"{index} / {FRAMES}", flush=True)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, args)
    print(destination)


def check(video, silent):
    cap = cv.VideoCapture(str(video))
    try:
        if not cap.isOpened():
            raise ValueError(f"Cannot open video: {video}")
        spec = tuple(
            cap.get(prop)
            for prop in (
                cv.CAP_PROP_FRAME_COUNT,
                cv.CAP_PROP_FPS,
                cv.CAP_PROP_FRAME_WIDTH,
                cv.CAP_PROP_FRAME_HEIGHT,
            )
        )
        if spec != (FRAMES, FPS, WIDTH, HEIGHT):
            raise ValueError(f"Unexpected frame count, fps, width or height: {spec}")
        print(f"{FRAMES} frames, {FPS} fps, {WIDTH} x {HEIGHT}")

        def take(t):
            cap.set(cv.CAP_PROP_POS_FRAMES, round(t * FPS))
            ok, image = cap.read()
            if not ok:
                raise ValueError(f"Cannot decode frame at {t} s")
            return image

        board(take, BUILD / "history-final.jpg")
    finally:
        cap.release()
    ff = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror", "-i", str(video)]
    subprocess.run([*ff, "-f", "null", "-"], check=True)
    if silent:
        print("Full decode OK. Skipped audio comparison.")
        return

    from scipy.signal import resample_poly

    validate_audio()
    raw = subprocess.check_output(
        [*ff, "-vn", "-ar", "48000", "-ac", "2", "-f", "f32le", "-"]
    )
    audio = np.frombuffer(raw, np.float32).reshape(-1, 2)
    # AAC may pad the last packet by up to one frame.
    if abs(len(audio) - 48000 * FRAMES / FPS) > 1024:
        raise ValueError(f"Unexpected audio duration: {len(audio) / 48000:.3f} s")
    with wave.open(str(AUDIO), "rb") as source:
        pcm = (
            np.frombuffer(source.readframes(source.getnframes()), "<i2").reshape(-1, 2)
            / 32768.0
        )
    reference = resample_poly(pcm, 5, 4, axis=0)
    # Skip the head and tail fades when measuring sync.
    middle = slice(48000, 50 * 48000)
    corr = np.corrcoef(audio[middle].ravel(), reference[middle].ravel())[0, 1]
    print(
        f"Full decode OK. Audio {len(audio) / 48000:.3f} s, peak {20 * np.log10(abs(audio).max()):.2f} dBFS, correlation {corr:.5f}"
    )
    if not np.isfinite(corr) or corr < 0.95:
        raise ValueError("Audio does not match the 0.8x reference")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("proof", help="Render a 20-frame storyboard into build/")
    render = modes.add_parser("render", help="Render a new video into build/")
    render.add_argument(
        "--silent", action="store_true", help="Render without the WAV file"
    )
    render.add_argument(
        "--output", type=Path, help="New MP4 path relative to the calling directory"
    )
    verify = modes.add_parser(
        "check", help="Decode and verify the archived film or another MP4"
    )
    verify.add_argument("video", nargs="?", type=Path, default=ORIGINAL)
    verify.add_argument("--silent", action="store_true", help="Skip audio comparison")
    args = parser.parse_args()
    BUILD.mkdir(exist_ok=True)
    if args.mode == "check":
        check(args.video.resolve(), args.silent)
        return
    if args.mode == "render":
        name = "history-silent.mp4" if args.silent else "history.mp4"
        destination = (args.output or BUILD / name).resolve()
        if destination.suffix.lower() != ".mp4" or destination.exists():
            parser.error(f"Choose an unused .mp4 path with --output: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)

    # The legacy compositing modules change cwd on import. Resolve paths first.
    from history_frames import final

    if args.mode == "proof":
        board(final, BUILD / "history-board.jpg")
    else:
        export(final, destination, args.silent)


if __name__ == "__main__":
    main()
