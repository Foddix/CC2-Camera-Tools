"""Export pinned sources into a fresh Linux directory, then apply the review series."""
import argparse
from pathlib import Path
import re
import subprocess
import tarfile

PIN = "5a2ea7fc03e707552701b1a69f463699cbd39230"
TOOLS = Path(__file__).resolve().parents[1]
CAM = Path("elegoo/extras/ai_camera")
SERIES = (
    "01-camera-720p.patch",
    "02-queue.patch",
    "03-integration.patch",
    "04-auto-offload.patch",
    "05-review.patch",
    "06-storage.patch",
)
LINKS = {
    "curl/bin/arm/libcurl.so": "libcurl.so.4.4.0",
    "curl/bin/arm/libcurl.so.4": "libcurl.so.4.4.0",
    "openssl/bin/arm/libcrypto.so": "libcrypto.so.1.1",
    "openssl/bin/arm/libssl.so": "libssl.so.1.1",
}


def redact_camera(content):
    # Mask upstream defaults before they can become diff context or build inputs.
    pattern = rb'(\bstd::string\s+(?:appid|license|token|channel|agora_pid|printer_id|print_id)\s*=\s*)"[^"\r\n]*"'
    cleaned, count = re.subn(pattern, rb'\1""', content)
    if count != 13:
        raise ValueError(f"Unexpected upstream camera defaults ({count})")
    return cleaned


def export(repo, target):
    if target.is_relative_to(TOOLS) or target.is_relative_to(repo):
        raise SystemExit("Select a new directory outside both repositories")
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    with subprocess.Popen(
        ["git", "-C", str(repo), "archive", "--format=tar", PIN,
         "LICENSE", str(CAM), "elegoo/lib"], stdout=subprocess.PIPE
    ) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as files:
            files.extractall(target, filter="data")
        if archive.wait():
            raise SystemExit("Could not export pinned source")
    camera = target / CAM / "module/camera/ai_camera.cpp"
    camera.write_bytes(redact_camera(camera.read_bytes()))
    # Unused example contains vendor credentials. Keep a stub for CMake discovery.
    example = target / CAM / "test/rtm_example.cpp"
    example.write_text('#error "Upstream RTC example excluded from review build"\n')
    for rel, name in LINKS.items():
        path = target / "elegoo/lib" / rel
        if path.is_symlink() or path.read_text().strip() != name or not path.with_name(name).is_file():
            raise ValueError(f"Unexpected library layout at {rel}")
        path.unlink()
        path.symlink_to(name)


def prepare(repo, target, through):
    export(repo, target)
    for name in SERIES[:through]:
        patch = str(TOOLS / "patches" / name)
        for flags in (["--check"], []):
            subprocess.run(["git", "apply", "--whitespace=nowarn", *flags, patch],
                           cwd=target, check=True)
        print(f"Applied {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--through", type=int, choices=range(len(SERIES) + 1),
                        default=len(SERIES), help="Stop after N patches for source review")
    args = parser.parse_args()
    prepare(args.upstream.resolve(), args.destination.resolve(), args.through)
