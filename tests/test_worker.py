"""Offline tests. Only the optional media test runs local FFmpeg and ffprobe."""

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "worker" / "worker.py"
spec = importlib.util.spec_from_file_location("cc2_worker", SOURCE)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

JOB_ID = "ab" * 32
JOB = dict(id=JOB_ID, fps=30, final_hold_seconds=3, has_final_frame=True)
STREAM = dict(codec_name="h264", width=1280, height=720, avg_frame_rate="30/1",
              pix_fmt="yuv420p", nb_read_frames="92")


def archive_of(*entries):
    """Build a tar in memory. None represents a symbolic link."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for name, content in entries:
            member = tarfile.TarInfo(name)
            if content is None:
                member.type = tarfile.SYMTYPE
                member.linkname = "1.jpeg"
                archive.addfile(member)
            else:
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
    return data.getvalue()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.frames = self.root / "frames"
        self.frames.mkdir()
        self.video = self.root / "video.mp4"
        self.video.write_bytes(b"synthetic placeholder")
        self.enterContext(patch.dict(os.environ, CC2_PRINTER_HOST="printer.invalid"))
        self.enterContext(patch.multiple(worker, ROOT=self.root,
                                         PROCESSING=self.root / "processing",
                                         COMPLETED=self.root / "completed"))
        worker.COMPLETED.mkdir()
        worker.PROCESSING.mkdir()
        # Block process launches by default, even with real SSH settings on the host.
        self.run_process = self.enterContext(patch.object(subprocess, "run"))
        self.run_process.side_effect = AssertionError("Unexpected subprocess call")

    def test_strict_host_key_and_dedicated_identity(self):
        command = worker.ssh_command()
        self.assertEqual(command[-1], "root@printer.invalid")
        for option in ("StrictHostKeyChecking=yes", "IdentitiesOnly=yes",
                       "BatchMode=yes", "UserKnownHostsFile=/keys/known_hosts"):
            self.assertIn(option, command)

    def test_invalid_or_missing_host_fails_before_io(self):
        del os.environ["CC2_PRINTER_HOST"]
        with self.assertRaises(ValueError):
            worker.main()
        for host in ("", "-option", "a@b", "host:port", "host\n", "a..b", "a b"):
            with self.subTest(host=host), patch.dict(os.environ, CC2_PRINTER_HOST=host):
                with self.assertRaises(ValueError):
                    worker.ssh_command()
        self.run_process.assert_not_called()

    def test_id_validation(self):
        self.assertTrue(worker.valid_id(JOB_ID))
        for value in (None, JOB_ID.upper(), JOB_ID[:-1], JOB_ID + "0", "g" * 64):
            self.assertFalse(worker.valid_id(value))
            with self.assertRaisesRegex(RuntimeError, "Invalid job ID"):
                worker.process_job({"id": value})
        self.run_process.assert_not_called()

    def test_claim_identity_is_checked(self):
        with patch.object(worker, "remote", return_value={"id": "c" * 64}):
            with self.assertRaisesRegex(RuntimeError, "Claimed job ID"):
                worker.process_job(JOB)
        self.assertFalse(list(worker.PROCESSING.iterdir()))

    def fetch(self, *entries):
        def fake_fetch(command, *, stdout, **kwargs):
            self.assertEqual(command[-2:], ["fetch", JOB_ID])
            stdout.write(archive_of(*entries))
        self.run_process.side_effect = fake_fetch
        return worker.fetch_frames(JOB_ID, self.root)

    def test_archive_roundtrip_and_numeric_order(self):
        frames = self.fetch(("./10.jpeg", b"second"), ("2.jpeg", b"first"),
                            ("./final.jpeg", b"last"))
        self.assertFalse((self.root / "frames.tar").exists())
        sequence, padding, count = worker.prepare_sequence(JOB, frames, self.root)
        self.assertEqual([p.read_bytes() for p in sorted(sequence.iterdir())],
                         [b"first", b"second", b"last"])
        self.assertTrue((sequence / "00000000.jpeg").samefile(frames / "2.jpeg"))
        self.assertEqual((padding, count), (89, 92))

    def test_tar_rejects_unexpected_members(self):
        for name, value in (("../1.jpeg", b"x"), ("/1.jpeg", b"x"),
                            ("frames/1.jpeg", b"x"), ("1.txt", b"x"),
                            ("1.jpeg", None), ("1.jpeg", b"")):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                self.fetch((name, value))
        self.assertFalse((self.root / "1.jpeg").exists())

    def test_tar_rejects_duplicate_members(self):
        with self.assertRaises(FileExistsError):
            self.fetch(("1.jpeg", b"a"), ("./1.jpeg", b"b"))

    def test_size_limits(self):
        with patch.object(worker, "MAX_FRAME_SIZE", 1):
            with self.assertRaisesRegex(RuntimeError, "Invalid JPEG size"):
                self.fetch(("1.jpeg", b"xx"))
        with patch.object(worker, "MAX_ARCHIVE_SIZE", 1):
            with self.assertRaisesRegex(RuntimeError, "Archive exceeds"):
                self.fetch(("1.jpeg", b"x"))
        with patch.object(worker, "MAX_VIDEO_SIZE", 1):
            self.mock_probe(STREAM)
            with self.assertRaisesRegex(RuntimeError, "Invalid MP4 size"):
                worker.verify_video(self.video, 92)

    def test_fallback_hold_and_missing_promised_frame(self):
        (self.frames / "1.jpeg").write_bytes(b"only")
        with self.assertRaisesRegex(RuntimeError, "Expected final"):
            worker.prepare_sequence(JOB, self.frames, self.root)
        with self.assertLogs(worker.log, level="WARNING"):
            _, padding, count = worker.prepare_sequence(
                dict(JOB, has_final_frame=False), self.frames, self.root)
        self.assertEqual((padding, count), (90, 91))

    def test_requires_numeric_frames_and_fixed_settings(self):
        with self.assertRaisesRegex(RuntimeError, "No numeric"):
            worker.prepare_sequence(JOB, self.frames, self.root)
        (self.frames / "1.jpeg").write_bytes(b"first")
        for setting in ({"fps": 25}, {"final_hold_seconds": 1}):
            with self.assertRaisesRegex(RuntimeError, "Unexpected video settings"):
                worker.prepare_sequence(dict(JOB, **setting), self.frames, self.root)

    def mock_probe(self, *streams):
        self.run_process.side_effect = None
        self.run_process.return_value.stdout = json.dumps({"streams": streams}).encode()

    def test_probe_metadata(self):
        self.mock_probe(STREAM)
        worker.verify_video(self.video, 92)
        for key in STREAM:
            self.mock_probe(dict(STREAM, **{key: "0"}))
            with self.subTest(field=key), self.assertRaisesRegex(RuntimeError, "validation"):
                worker.verify_video(self.video, 92)
        self.mock_probe()
        with self.assertRaisesRegex(RuntimeError, "Invalid video stream"):
            worker.verify_video(self.video, 92)

    def test_upload_confirmation(self):
        payload = self.video.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        reply = dict(state="completed", sha256=digest, video_size=len(payload))

        def respond(*args, stdin, timeout):
            self.assertEqual(args, ("upload", JOB_ID, str(len(payload)), digest))
            self.assertEqual(stdin.read(), payload)
            return reply

        with patch.object(worker, "progress"), patch.object(worker, "remote", respond):
            self.assertEqual(worker.upload(JOB_ID, self.video), reply)
            for key, wrong in (("state", "processing"), ("sha256", "bad"), ("video_size", 0)):
                with patch.dict(reply, {key: wrong}), self.assertRaisesRegex(RuntimeError, "integrity"):
                    worker.upload(JOB_ID, self.video)

    def test_local_copy_survives_upload_failure(self):
        with patch.object(worker, "remote", return_value=JOB), \
                patch.object(worker, "fetch_frames", return_value=self.frames), \
                patch.object(worker, "encode", return_value=self.video), \
                patch.object(worker, "upload", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                worker.process_job(JOB)
        completed = worker.COMPLETED / JOB_ID
        self.assertEqual((completed / "video.mp4").read_bytes(), self.video.read_bytes())
        self.assertFalse((completed / "result.json").exists())
        self.assertTrue((worker.PROCESSING / JOB_ID / "job.json").exists())

    def test_retry_uses_durable_candidate_without_reencoding(self):
        destination = worker.COMPLETED / JOB_ID
        with patch.object(worker, "remote", return_value=JOB), \
                patch.object(worker, "fetch_frames", return_value=self.frames), \
                patch.object(worker, "encode", return_value=self.video), \
                patch.object(worker, "upload", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                worker.process_job(JOB)
        candidate = worker.candidate_details(destination)
        self.assertIsNotNone(candidate)
        result = dict(id=JOB_ID, state="completed", sha256=candidate["sha256"],
                      video_size=candidate["video_size"])
        with patch.object(worker, "remote", side_effect=[JOB, result, {"ok": True}]) as remote, \
                patch.object(worker, "encode") as encode, \
                patch.object(worker, "fetch_frames") as fetch, \
                patch.object(worker, "upload") as upload:
            worker.process_job(JOB)
            encode.assert_not_called()
            fetch.assert_not_called()
            upload.assert_not_called()
            self.assertEqual(remote.call_args_list[1].args,
                             ("recover_upload", JOB_ID, str(candidate["video_size"]), candidate["sha256"]))
        self.assertTrue((destination / "backup-ack.json").is_file())

    def test_backup_recovery_after_lost_upload_response(self):
        destination = worker.COMPLETED / JOB_ID
        destination.mkdir()
        payload = self.video.read_bytes()
        (destination / "video.mp4").write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        result = dict(id=JOB_ID, state="completed", sha256=digest, video_size=len(payload))
        with patch.object(worker, "remote", side_effect=[TimeoutError, result, {"ok": True}]) as remote:
            with self.assertRaises(TimeoutError):
                worker.acknowledge_backup(destination)
            self.assertFalse((destination / "backup-ack.json").exists())
            worker.reconcile_backups()
            self.assertEqual(remote.call_args_list[-1].args,
                             ("ack_backup", JOB_ID, str(len(payload)), digest))
        self.assertTrue((destination / "result.json").is_file())
        self.assertTrue((destination / "backup-ack.json").is_file())

    def test_backup_receipt_requires_matching_local_file(self):
        destination = worker.COMPLETED / JOB_ID
        destination.mkdir()
        (destination / "video.mp4").write_bytes(b"corrupted")
        (destination / "result.json").write_text(json.dumps(
            dict(id=JOB_ID, state="completed", sha256="0" * 64, video_size=9)))
        with patch.object(worker, "remote") as remote:
            with self.assertRaisesRegex(RuntimeError, "no longer matches"):
                worker.acknowledge_backup(destination)
            remote.assert_not_called()
        self.assertFalse((destination / "backup-ack.json").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "FFmpeg and ffprobe required")
    def test_real_encoding_with_and_without_parked_frame(self):
        # Allow only the local encoder and probe. All sources are synthetic.
        def media_only(command, **kwargs):
            self.assertIn(command[0], ("ffmpeg", "ffprobe"))
            return run_local(command, **kwargs)

        self.run_process.side_effect = media_only
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                        "-i", "color=c=red:size=160x90", "-frames:v", "1",
                        str(self.frames / "1.jpeg")], check=True, timeout=30)
        shutil.copyfile(self.frames / "1.jpeg", self.frames / "2.jpeg")
        for parked in (False, True):
            if parked:
                shutil.copyfile(self.frames / "2.jpeg", self.frames / "final.jpeg")
            with self.subTest(parked=parked), patch.object(worker, "progress"):
                output = worker.encode(dict(JOB, has_final_frame=parked), self.frames, self.root)
                worker.verify_video(output, 92)
                self.assertFalse((self.root / "video.part.mp4").exists())


run_local = subprocess.run

if __name__ == "__main__":
    unittest.main()
