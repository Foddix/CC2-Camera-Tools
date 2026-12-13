"""Native Linux protocol tests. Set CC2_SOURCE to a patched CentauriCarbon2 tree.

Requires a host C++11 compiler, OpenSSL development files and /bin/tar.
Neither SSH nor the camera executable is launched. The sample payload tests
transport integrity only. Media encoding is covered by the worker tests.
"""

import hashlib
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


TESTS = Path(__file__).resolve().parent
NAME = "Fixture with spaces"
JOB = hashlib.sha256(NAME.encode()).hexdigest()
FRAMES = {"0001.jpeg": b"first", "0002.jpeg": b"second", "final.jpeg": b"last"}
PAYLOAD = b"transport test" * 5400  # Cross a 64 KiB read boundary.
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
UPLOAD = f"upload {JOB} {len(PAYLOAD)} {DIGEST}"


@unittest.skipUnless(sys.platform == "linux" and os.getenv("CC2_SOURCE"),
                     "Set CC2_SOURCE on Linux to test the patched queue and helper")
class HelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="cc2-helper-", dir="/tmp")
        cls.addClassCleanup(tmp.cleanup)
        build = Path(tmp.name)
        cls.device = build / "device"
        elegoo = Path(os.environ["CC2_SOURCE"]).resolve() / "elegoo"
        module = elegoo / "extras/ai_camera/module/offload"
        # Fail before compiling if the production path layout has changed.
        for source, expected in ((module / "storage_policy.h", 0),
                                 (module / "offload_queue.h", 0),
                                 (module / "offload_queue.cpp", 3),
                                 (TESTS.parent / "helper/main.cpp", 2),
                                 (TESTS / "queue_fixture.cpp", 0)):
            text = source.read_text(encoding="utf-8")
            redirected = text.replace("/opt/usr/", f"{cls.device}/")
            if text.count("/opt/usr/") != expected or "/opt/" in redirected:
                raise RuntimeError(f"Check device path redirection in {source.name}")
            (build / source.name).write_text(redirected, encoding="utf-8")

        cxx = shlex.split(os.environ.get("CXX", "c++"))
        flags = ["-std=c++11", "-I", str(elegoo / "lib/nlohmann")]
        subprocess.run(cxx + flags + ["-c", "offload_queue.cpp"], cwd=build, check=True)
        cls.fixture = build / "fixture"
        cls.helper = build / "helper"
        for target, source in ((cls.fixture, "queue_fixture.cpp"), (cls.helper, "main.cpp")):
            subprocess.run(cxx + flags + ["-DCC2_TEST_QUEUE", source, "offload_queue.o",
                                           "-lcrypto", "-o", target], cwd=build, check=True)
            if b"/opt/" in target.read_bytes():
                raise RuntimeError("Unexpected device path in test executable")

    def setUp(self):
        self.device.mkdir()
        self.addCleanup(shutil.rmtree, self.device)
        self.pictures = self.device / "picture" / NAME
        self.pictures.mkdir(parents=True)
        self.video = self.device / "video" / (NAME + ".mp4")
        self.video.parent.mkdir()
        self.queue = self.device / "cc2-timelapse-queue"
        self.job = self.queue / JOB
        for name, data in FRAMES.items():
            (self.pictures / name).write_bytes(data)

    def invoke(self, *args, command=None, data=b"", ok=True):
        env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
        if command is not None:
            env["SSH_ORIGINAL_COMMAND"] = command
        result = subprocess.run(args, cwd=self.device, env=env, input=data,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        if not ok and args[0] == self.helper:
            self.assertTrue(result.stderr.startswith(b"ERROR: "), result.stderr)
            self.assertEqual(result.stdout, b"")
        return result.stdout

    def request(self, command, data=b"", ok=True):
        output = self.invoke(self.helper, command=command, data=data, ok=ok)
        if ok:
            return json.loads(output)

    def enqueue(self):
        result = self.invoke(self.fixture, "enqueue", NAME)
        self.assertEqual(result.decode().strip(), JOB)

    def claim(self):
        self.enqueue()
        self.assertEqual(self.request(f"claim {JOB}")["state"], "processing")

    def test_storage_gc_requires_receipt_and_notification(self):
        self.claim()
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")
        self.request(UPLOAD, PAYLOAD)
        self.invoke(self.fixture, "notify", JOB)
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")
        self.request(f"ack_backup {JOB} {len(PAYLOAD)} {'0' * 64}", ok=False)
        self.request(f"ack_backup {JOB} {len(PAYLOAD)} {DIGEST}")
        self.assertEqual(self.invoke(self.fixture, "audit", NAME).strip(), b"3")
        self.assertEqual(len(list((self.job / "frames").iterdir())), 3)
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"3")
        self.assertEqual(list((self.job / "frames").iterdir()), [])
        self.assertEqual(list(self.pictures.iterdir()), [])
        self.assertEqual(self.video.read_bytes(), PAYLOAD)
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")

    def authorize_gc(self, name=NAME):
        job_id = hashlib.sha256(name.encode()).hexdigest()
        self.invoke(self.fixture, "enqueue", name)
        self.request(f"claim {job_id}")
        self.request(f"upload {job_id} {len(PAYLOAD)} {DIGEST}", PAYLOAD)
        self.request(f"ack_backup {job_id} {len(PAYLOAD)} {DIGEST}")
        self.invoke(self.fixture, "notify", job_id)
        return self.queue / job_id

    def test_gc_fifo_and_batch_limit(self):
        old = self.authorize_gc()
        name = "Other capture"
        pictures = self.pictures.with_name(name)
        pictures.mkdir()
        (pictures / "0001.jpeg").write_bytes(b"new")
        new = self.authorize_gc(name)
        # Force the creation order independently of clock resolution.
        os.utime(old / "job.json", ns=(1_000_000_000, 2_000_000_000))
        for frame in (old / "frames").iterdir():
            os.utime(frame, ns=(1_000_000_000, 1_000_000_000))
        self.assertEqual(self.invoke(self.fixture, "gc-one", NAME).strip(), b"1")
        self.assertEqual(len(list((old / "frames").iterdir())), 2)
        self.assertEqual(len(list((new / "frames").iterdir())), 1)

    def test_gc_lock_and_pending_worker_offline(self):
        self.enqueue()
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")
        self.assertEqual(len(list((self.job / "frames").iterdir())), 3)
        self.authorize_gc()
        with (self.queue / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")
            self.request("list", ok=False)
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"3")

    def test_gc_interrupted_unlink_reused_and_modified_sources(self):
        self.authorize_gc()
        # Simulate interruption between original unlink and queue unlink.
        (self.pictures / "0001.jpeg").unlink()
        # A new inode with the same name must not be deleted.
        (self.pictures / "0001.jpeg").write_bytes(b"new capture")
        # In-place modification of a shared inode must preserve both links.
        modified = self.pictures / "0002.jpeg"
        modified.write_bytes(b"changed")
        future = (self.job / "job.json").stat().st_mtime_ns + 2_000_000_000
        os.utime(modified, ns=(future, future))
        (self.pictures / "unrelated.txt").write_text("keep")
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"2")
        self.assertEqual((self.pictures / "0001.jpeg").read_bytes(), b"new capture")
        self.assertEqual((self.job / "frames" / "0002.jpeg").read_bytes(), b"changed")
        self.assertTrue((self.pictures / "unrelated.txt").is_file())
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")

    def test_gc_waits_for_notification_and_status_survives_it(self):
        self.claim()
        self.request(UPLOAD, PAYLOAD)
        self.request(f"ack_backup {JOB} {len(PAYLOAD)} {DIGEST}")
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"0")
        self.invoke(self.fixture, "notify", JOB)
        self.assertEqual(self.request("list"), [])
        self.assertEqual(self.request(f"status {JOB}")["sha256"], DIGEST)
        self.assertEqual(self.invoke(self.fixture, "gc", NAME).strip(), b"3")

    def test_enqueue_is_idempotent_and_protects_frames(self):
        (self.pictures / "notes.txt").write_text("ignored")
        self.enqueue()
        self.enqueue()
        row, = self.request("list")
        self.assertEqual((row["id"], row["state"], row["has_final_frame"]),
                         (JOB, "pending", True))
        self.assertEqual((row["width"], row["height"], row["fps"]), (1280, 720, 30))
        frames = self.job / "frames"
        self.assertEqual({p.name for p in frames.iterdir()}, set(FRAMES))
        for name, data in FRAMES.items():
            source = self.pictures / name
            self.assertTrue(source.samefile(frames / name))
            source.unlink()
            self.assertEqual((frames / name).read_bytes(), data)
        self.enqueue()

    def test_final_frame_is_optional_but_numeric_frames_are_required(self):
        (self.pictures / "final.jpeg").unlink()
        self.enqueue()
        self.assertFalse(self.request("list")[0]["has_final_frame"])
        other = self.pictures.with_name("No layers")
        other.mkdir()
        (other / "final.jpeg").write_bytes(b"last")
        self.invoke(self.fixture, "enqueue", other.name, ok=False)

    def test_bad_frame_rolls_back_staging(self):
        bad = self.pictures / "0003.jpeg"
        bad.touch()
        self.invoke(self.fixture, "enqueue", NAME, ok=False)
        bad.unlink()
        bad.symlink_to("0001.jpeg")
        self.invoke(self.fixture, "enqueue", NAME, ok=False)
        self.assertEqual(list(self.queue.iterdir()), [])
        self.assertEqual((self.pictures / "0001.jpeg").stat().st_nlink, 1)

    def test_invalid_manifests_are_hidden_and_not_claimable(self):
        self.enqueue()
        manifest = self.job / "job.json"
        original = json.loads(manifest.read_text())
        for field, value in (("id", "0" * 64), ("version", 2), ("video_dir", "other"),
                             ("video_path", "other.mp4"), ("width", 1921), ("fps", 0),
                             ("height", 1081), ("final_hold_seconds", 5)):
            with self.subTest(field=field):
                manifest.write_text(json.dumps({**original, field: value}))
                self.assertEqual(self.request("list"), [])
                self.request(f"claim {JOB}", ok=False)
        manifest.write_text("{")
        self.assertEqual(self.request("list"), [])

    def test_commands_require_supported_action_syntax_and_state(self):
        self.enqueue()
        for command in (None, "", " " * 257, "unknown", "list extra", "claim invalid",
                        f"claim {JOB.upper()}", f"fetch {JOB}", f"progress {JOB} 20",
                        f"retry {JOB}", f"fail {JOB}", UPLOAD):
            with self.subTest(command=command):
                self.request(command, ok=False)
        self.invoke(self.fixture, "notify", JOB, ok=False)
        self.assertEqual(self.request("list")[0]["state"], "pending")

    def test_claim_fetch_and_monotonic_progress(self):
        self.claim()
        data = self.invoke(self.helper, command=f"fetch {JOB}")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            files = {Path(m.name).name: archive.extractfile(m).read()
                     for m in archive if m.isfile()}
        self.assertEqual(files, FRAMES)
        for value in ("-1", "101", "nan", "inf", "20x"):
            self.request(f"progress {JOB} {value}", ok=False)
        self.request(f"progress {JOB} 34.5")
        self.request(f"progress {JOB} 20")
        self.assertEqual(self.request(f"claim {JOB}")["progress"], 34.5)

    def test_interrupted_job_retry_and_failure_notification(self):
        self.claim()
        self.request(f"progress {JOB} 70")
        self.request(f"retry {JOB}")
        row, = self.request("list")
        self.assertEqual((row["state"], row["progress"]), ("pending", 0))
        self.claim()
        self.request(f"fail {JOB}")
        row, = self.request("list")
        self.assertEqual(row["state"], "failed")
        self.assertTrue(row["error"])
        self.request(f"retry {JOB}", ok=False)
        self.invoke(self.fixture, "notify", JOB)
        self.assertEqual(self.request("list"), [])
        self.assertTrue((self.job / "frames" / "0001.jpeg").is_file())

    def test_upload_verification_and_replay(self):
        self.claim()
        row = self.request(UPLOAD, PAYLOAD)
        self.assertEqual((row["state"], row["progress"]), ("completed", 100))
        self.assertEqual((row["video_size"], row["sha256"]), (len(PAYLOAD), DIGEST))
        self.assertEqual(self.video.read_bytes(), PAYLOAD)
        self.assertEqual(self.request(UPLOAD, PAYLOAD), row)
        self.invoke(self.fixture, "notify", JOB)
        self.assertEqual(self.request("list"), [])
        self.assertEqual((self.job / "notified").read_text(), "1")

    def test_recover_upload_after_publication_before_state_commit(self):
        self.claim()
        # Simulate the durable link after publication, before result/state commit.
        self.video.write_bytes(PAYLOAD)
        self.assertEqual(self.request(f"status {JOB}")["state"], "processing")
        self.request(f"recover_upload {JOB} {len(PAYLOAD)} {'0' * 64}", ok=False)
        self.assertEqual(self.request(f"status {JOB}")["state"], "processing")
        result = self.request(f"recover_upload {JOB} {len(PAYLOAD)} {DIGEST}")
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["sha256"], DIGEST)
        self.assertEqual(self.video.read_bytes(), PAYLOAD)
        self.assertEqual(self.request(f"recover_upload {JOB} {len(PAYLOAD)} {DIGEST}"), result)

    def test_bad_upload_does_not_publish_or_leave_partial_files(self):
        self.claim()
        for size, digest in ((0, DIGEST), (2**30 + 1, DIGEST), (len(PAYLOAD) - 1, DIGEST),
                             (len(PAYLOAD) + 1, DIGEST), (len(PAYLOAD), "0" * 64),
                             (len(PAYLOAD), "invalid")):
            with self.subTest(size=size, digest=digest):
                self.request(f"upload {JOB} {size} {digest}", PAYLOAD, ok=False)
                self.assertEqual(list(self.video.parent.iterdir()), [])
                self.assertFalse((self.job / "result.json").exists())
                self.assertEqual(self.request("list")[0]["state"], "processing")

    def test_existing_different_video_is_preserved(self):
        self.claim()
        previous = b"x" * len(PAYLOAD)
        self.video.write_bytes(previous)
        self.request(UPLOAD, PAYLOAD, ok=False)
        self.assertEqual(self.video.read_bytes(), previous)
        self.assertEqual(self.request("list")[0]["state"], "processing")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "FFmpeg and ffprobe required")
    def test_worker_to_native_helper_roundtrip(self):
        source = TESTS.parent / "worker/worker.py"
        spec = importlib.util.spec_from_file_location("offline_worker", source)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        worker.PROCESSING = self.device / "processing"
        worker.COMPLETED = self.device / "completed"
        worker.PROCESSING.mkdir()
        worker.COMPLETED.mkdir()
        for frame, color in zip(FRAMES, ("red", "green", "blue")):
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y",
                            "-f", "lavfi", "-i", f"color=c={color}:size=160x90",
                            "-frames:v", "1", self.pictures / frame], check=True, timeout=30)
        self.enqueue()
        run = subprocess.run

        def local_only(argv, **kwargs):
            if argv[0] in ("ffmpeg", "ffprobe"):
                return run(argv, **kwargs)
            self.assertEqual(argv[0], "offline-adapter")
            return run([self.helper], env={"LC_ALL": "C", "PATH": "/usr/bin:/bin",
                        "SSH_ORIGINAL_COMMAND": " ".join(argv[1:])}, **kwargs)

        with patch.object(worker, "ssh_command", return_value=["offline-adapter"]), \
                patch.object(subprocess, "run", side_effect=local_only):
            job, = worker.remote("list")
            worker.process_job(job)
            result, = worker.remote("list")
            worker.verify_video(self.video, 92)
        local = worker.COMPLETED / JOB / "video.mp4"
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["sha256"], worker.sha256_file(local))
        self.assertEqual(local.read_bytes(), self.video.read_bytes())
        self.invoke(self.fixture, "notify", JOB)
        self.assertEqual(self.request("list"), [])


if __name__ == "__main__":
    unittest.main()
