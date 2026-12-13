"""CC2 TimeLapse Offload V4.2 (experimental). See README.md."""

import fcntl
import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import time

from pathlib import Path

ROOT = Path("/data")
INCOMING = ROOT / "incoming"
PROCESSING = ROOT / "processing"
COMPLETED = ROOT / "completed"
FAILED = ROOT / "failed"
LOGS = ROOT / "logs"

POLL_INTERVAL = 5
MAX_VIDEO_SIZE = 1024 ** 3
MAX_FRAME_SIZE = 8 * 1024 ** 2
MAX_ARCHIVE_SIZE = 6 * 1024 ** 3

SSH_OPTIONS = [
    "ssh",
    "-T",
    "-i", "/keys/id_ed25519",
    "-o", "IdentitiesOnly=yes",
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "UserKnownHostsFile=/keys/known_hosts",
    "-o", "ConnectTimeout=10",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=3",
]

log = logging.getLogger("cc2-worker")


def ssh_command():
    host = os.environ.get("CC2_PRINTER_HOST", "")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not (1 <= len(host) <= 253 and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in host.split(".")
        )):
            raise ValueError("Set CC2_PRINTER_HOST to a hostname or IP address") from None
    if "%" in host:
        raise ValueError("Scoped IP addresses are unsupported")
    return SSH_OPTIONS + [f"root@{host}"]


def remote(*args, stdin=None, timeout=60):
    result = subprocess.run(
        ssh_command() + list(args),
        stdin=stdin if stdin is not None
        else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=True
    )

    return json.loads(result.stdout)


def valid_id(job_id):
    return isinstance(job_id, str) and bool(
        re.fullmatch(r"[a-f0-9]{64}", job_id)
    )


def progress(job_id, value):
    try:
        remote("progress", job_id, str(value))
    except Exception as exc:
        log.warning("Progress update failed: %s", type(exc).__name__)


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)

            if not chunk:
                break

            digest.update(chunk)

    return digest.hexdigest()


def fetch_frames(job_id, directory):
    archive = directory / "frames.tar"
    temporary = directory / "frames.tar.part"

    with temporary.open("wb") as output:
        subprocess.run(
            ssh_command() + ["fetch", job_id],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.PIPE,
            check=True,
            timeout=3600
        )

    if temporary.stat().st_size > MAX_ARCHIVE_SIZE:
        raise RuntimeError("Archive exceeds size limit")

    temporary.replace(archive)

    frames = directory / "frames"

    if frames.exists():
        shutil.rmtree(frames)

    frames.mkdir()

    total = 0

    with tarfile.open(archive, "r:") as tar:
        for member in tar:
            name = member.name

            if name in (".", "./"):
                continue

            if name.startswith("./"):
                name = name[2:]

            if not re.fullmatch(
                r"(?:[0-9]+|final)\.jpeg", name
            ):
                raise RuntimeError(
                    "Unexpected archive member"
                )

            if not member.isfile():
                raise RuntimeError(
                    "Invalid archive file type"
                )

            if not 0 < member.size <= MAX_FRAME_SIZE:
                raise RuntimeError(
                    "Invalid JPEG size"
                )

            total += member.size

            if total > MAX_ARCHIVE_SIZE:
                raise RuntimeError(
                    "Extracted data exceeds limit"
                )

            source = tar.extractfile(member)

            if source is None:
                raise RuntimeError(
                    "Cannot extract JPEG"
                )

            with source, (frames / name).open("xb") as dst:
                shutil.copyfileobj(source, dst)

    archive.unlink()

    return frames


def prepare_sequence(job, frames, directory):
    sequence = directory / "sequence"

    if sequence.exists():
        shutil.rmtree(sequence)

    sequence.mkdir()

    pictures = sorted(
        (
            p for p in frames.iterdir()
            if re.fullmatch(r"[0-9]+\.jpeg", p.name)
        ),
        key=lambda p: int(p.stem)
    )

    if not pictures:
        raise RuntimeError("No numeric JPEG frames")

    for index, picture in enumerate(pictures):
        os.link(
            picture,
            sequence / f"{index:08d}.jpeg"
        )

    final_frame = frames / "final.jpeg"
    fps = int(job["fps"])
    hold = int(job["final_hold_seconds"])

    if fps != 30 or hold != 3:
        raise RuntimeError("Unexpected video settings")

    if job["has_final_frame"] and not final_frame.is_file():
        raise RuntimeError("Expected final JPEG missing")

    if final_frame.is_file():
        os.link(
            final_frame,
            sequence / f"{len(pictures):08d}.jpeg"
        )

        padding = fps * hold - 1
        expected_frames = len(pictures) + fps * hold

    else:
        log.warning(
            "Final parked frame missing; "
            "holding last available frame"
        )

        padding = fps * hold
        expected_frames = len(pictures) + padding

    return sequence, padding, expected_frames


def verify_video(path, expected_frames):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-count_frames",
            "-show_entries",
            "stream=codec_name,width,height,"
            "avg_frame_rate,pix_fmt,nb_read_frames",
            "-of", "json",
            str(path)
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
        timeout=1800
    )

    streams = json.loads(result.stdout)["streams"]

    if len(streams) != 1:
        raise RuntimeError("Invalid video stream")

    stream = streams[0]

    if (
        stream["codec_name"] != "h264"
        or stream["width"] != 1280
        or stream["height"] != 720
        or stream["avg_frame_rate"] != "30/1"
        or stream["pix_fmt"] != "yuv420p"
        or int(stream["nb_read_frames"]) != expected_frames
    ):
        raise RuntimeError(
            "Video validation failed: " + str(stream)
        )

    size = path.stat().st_size

    if not 0 < size <= MAX_VIDEO_SIZE:
        raise RuntimeError("Invalid MP4 size")


def encode(job, frames, directory):
    job_id = job["id"]

    sequence, padding, expected_frames = prepare_sequence(
        job, frames, directory
    )

    output = directory / "video.mp4"

    temporary = directory / "video.part.mp4"

    progress(job_id, 30)

    filters = (
        "scale=1280:720:"
        "in_range=full:out_range=limited,"
        "format=yuv420p,"
        f"tpad=stop_mode=clone:stop={padding}"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel", "error",
            "-xerror",
            "-y",
            "-framerate", "30",
            "-start_number", "0",
            "-i", str(sequence / "%08d.jpeg"),
            "-vf", filters,
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-profile:v", "baseline",
            "-level:v", "3.1",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(temporary)
        ],
        check=True,
        timeout=7200
    )

    progress(job_id, 75)

    verify_video(temporary, expected_frames)

    temporary.replace(output)

    return output


def upload(job_id, video):
    size = video.stat().st_size
    digest = sha256_file(video)

    progress(job_id, 85)

    with video.open("rb") as stream:
        result = remote(
            "upload",
            job_id,
            str(size),
            digest,
            stdin=stream,
            timeout=3600
        )

    if (
        result.get("state") != "completed"
        or result.get("sha256") != digest
        or int(result.get("video_size", 0)) != size
    ):
        raise RuntimeError(
            "Printer did not confirm video integrity"
        )

    return result


def sync_file(path):
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_json(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    sync_directory(path.parent)


def acknowledge_backup(destination):
    job_id = destination.name
    if not valid_id(job_id):
        raise RuntimeError("Invalid backup directory")
    result_path = destination / "result.json"
    # The upload may have committed just before the response was lost. Query
    # by ID rather than relying on list, which hides notified jobs.
    result = (json.loads(result_path.read_text()) if result_path.is_file()
              else remote("status", job_id))
    video = destination / "video.mp4"
    size = video.stat().st_size
    digest = sha256_file(video)
    if (result.get("id", job_id) != job_id or
            result.get("state") != "completed" or
            result.get("sha256") != digest or
            result.get("video_size") != size):
        raise RuntimeError("Local backup no longer matches upload")
    sync_file(video)
    if not result_path.is_file():
        durable_json(result_path, result)
    sync_file(result_path)
    sync_directory(destination)
    sync_directory(destination.parent)
    reply = remote("ack_backup", job_id, str(size), digest)
    if reply.get("ok") is not True:
        raise RuntimeError("Printer did not accept backup receipt")
    durable_json(destination / "backup-ack.json", {"sha256": digest, "video_size": size})


def reconcile_backups(cursor=0):
    # Retry a lost receipt even if the camera has hidden the notified job.
    candidates = sorted(p for p in COMPLETED.iterdir()
                        if valid_id(p.name) and p.is_dir()
                        and (p / "video.mp4").is_file()
                        and not (p / "backup-ack.json").is_file())
    if not candidates:
        return 0
    start = cursor % len(candidates)
    for offset in range(min(4, len(candidates))):
        try:
            acknowledge_backup(candidates[(start + offset) % len(candidates)])
        except Exception as exc:
            log.warning("Backup receipt deferred: %s", type(exc).__name__)
    return start + 4


def candidate_details(destination):
    """Reuse only a locally validated, durable candidate from this job."""
    video = destination / "video.mp4"
    manifest = destination / "candidate.json"
    if not video.is_file() or not manifest.is_file():
        return None
    try:
        candidate = json.loads(manifest.read_text())
        size = video.stat().st_size
        digest = sha256_file(video)
        if (candidate.get("id") != destination.name or
                not 0 < size <= MAX_VIDEO_SIZE or
                candidate.get("video_size") != size or
                candidate.get("sha256") != digest):
            return None
        return candidate
    except (OSError, ValueError, AttributeError):
        return None


def recover_or_upload(job_id, destination, candidate):
    video = destination / "video.mp4"
    try:
        result = remote("recover_upload", job_id,
                        str(candidate["video_size"]), candidate["sha256"])
    except subprocess.CalledProcessError:
        # No matching published file, or an older helper. Retry the upload
        # using exactly the same durable bytes; never re-encode on this path.
        return upload(job_id, video)
    if (result.get("id", job_id) != job_id or
            result.get("state") != "completed" or
            result.get("video_size") != candidate["video_size"] or
            result.get("sha256") != candidate["sha256"]):
        raise RuntimeError("Recovered video does not match local candidate")
    return result


def process_job(job):
    job_id = job["id"]

    if not valid_id(job_id):
        raise RuntimeError("Invalid job ID")

    log.info("Processing job")

    job = remote("claim", job_id)
    if job.get("id") != job_id:
        raise RuntimeError("Claimed job ID does not match the requested ID")

    directory = PROCESSING / job_id
    directory.mkdir(exist_ok=True)

    metadata = directory / "job.json"

    metadata.write_text(
        json.dumps(job, indent=2),
        encoding="utf-8"
    )

    destination = COMPLETED / job_id
    destination.mkdir(exist_ok=True)
    local_video = destination / "video.mp4"
    candidate = candidate_details(destination)

    if candidate is not None:
        result = recover_or_upload(job_id, destination, candidate)
    else:
        progress(job_id, 5)
        frames = fetch_frames(job_id, directory)
        progress(job_id, 20)
        video = encode(job, frames, directory)

        # The candidate is persisted before uploading. A crash or lost
        # connection must not force a new encode of a partly published job.
        local_temporary = destination / "video.part.mp4"
        shutil.copy2(video, local_temporary)
        sync_file(local_temporary)
        local_temporary.replace(local_video)
        sync_directory(destination)
        sync_directory(COMPLETED)
        durable_json(destination / "candidate.json", {
            "id": job_id, "video_size": local_video.stat().st_size,
            "sha256": sha256_file(local_video)
        })
        result = upload(job_id, local_video)

    durable_json(destination / "result.json", result)

    shutil.copy2(metadata, destination / "job.json")
    try:
        acknowledge_backup(destination)
    except Exception as exc:
        log.warning("Backup receipt deferred: %s", type(exc).__name__)

    # Preserve downloaded JPEGs on the host. A matching receipt allows
    # the printer to reclaim only completed and notified JPEGs in safe mode.

    log.info("Job completed")


def main():
    ssh_command()  # Fail before touching data if the destination is missing.
    for directory in (INCOMING, PROCESSING, COMPLETED, FAILED, LOGS):
        directory.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    lock = (ROOT / "worker.lock").open("a")

    fcntl.flock(
        lock.fileno(),
        fcntl.LOCK_EX | fcntl.LOCK_NB
    )

    log.info("CC2 timelapse worker started")

    retry_after = {}
    receipt_cursor = 0
    next_receipt_check = 0

    while True:
        try:
            if time.monotonic() >= next_receipt_check:
                receipt_cursor = reconcile_backups(receipt_cursor)
                next_receipt_check = time.monotonic() + 60
            jobs = remote("list")

            for job in jobs:
                if job["state"] not in (
                    "pending", "processing"
                ):
                    continue

                job_id = job["id"]

                if not valid_id(job_id):
                    log.error("Invalid remote job ID")
                    continue

                if time.monotonic() < retry_after.get(
                    job_id, 0
                ):
                    continue

                try:
                    process_job(job)

                    retry_after.pop(job_id, None)

                except Exception as exc:
                    log.error("Job interrupted: %s", type(exc).__name__)

                    retry_after[job_id] = (
                        time.monotonic() + 60
                    )

                    # Keep remote state and original frames.
                    # Retry after connection or PC recovery.

        except Exception as exc:
            log.error("Queue connection failed: %s", type(exc).__name__)

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
