from pathlib import Path
import shutil
import os
import tempfile

import argparse

parser = argparse.ArgumentParser(description="Replay only on a disposable pre-integration export")
parser.add_argument("export", type=Path)
args = parser.parse_args()
root = args.export.resolve()
if (root / ".git").exists() or not (root / "elegoo/extras/ai_camera").is_dir():
    raise SystemExit("Expected a disposable source export without .git")
(root / "camera-backup").mkdir(mode=0o700, exist_ok=True)

source = root / (
    "elegoo/extras/ai_camera/"
    "module/offload/offload_queue.cpp"
)

backup = root / (
    "camera-backup/offload_queue-before-hardlinks.cpp"
)

text = source.read_text(encoding="utf-8")

def replace_once(old, new):
    global text

    if text.count(old) != 1:
        raise RuntimeError("Unexpected source: " + old[:80])

    text = text.replace(old, new, 1)


replace_once(
    "bool IsValidState(const std::string& state) {",
    r'''
void RemoveProtectedFrames(const std::string& path) {
    DIR* dir = opendir(path.c_str());

    if (!dir) {
        return;
    }

    struct dirent* entry;

    while ((entry = readdir(dir)) != nullptr) {
        const std::string name = entry->d_name;

        if (IsNumericJpeg(name) || name == "final.jpeg") {
            unlink((path + "/" + name).c_str());
        }
    }

    closedir(dir);
    rmdir(path.c_str());
}

bool ProtectFrames(
    const std::string& source,
    const std::string& destination,
    bool has_final) {

    if (mkdir(destination.c_str(), 0700) != 0) {
        return false;
    }

    DIR* dir = opendir(source.c_str());

    if (!dir) {
        rmdir(destination.c_str());
        return false;
    }

    bool ok = true;
    bool final_found = false;
    size_t count = 0;

    while (true) {
        errno = 0;

        struct dirent* entry = readdir(dir);

        if (!entry) {
            if (errno != 0) {
                ok = false;
            }
            break;
        }

        const std::string name = entry->d_name;

        const bool numeric = IsNumericJpeg(name);
        const bool final_frame = name == "final.jpeg";

        if (!numeric && !final_frame) {
            continue;
        }

        const std::string src = source + "/" + name;
        const std::string dst = destination + "/" + name;

        struct stat st {};

        if (lstat(src.c_str(), &st) != 0
            || !S_ISREG(st.st_mode)
            || st.st_size <= 0) {

            ok = false;
            break;
        }

        if (link(src.c_str(), dst.c_str()) != 0) {
            ok = false;
            break;
        }

        if (numeric) {
            ++count;
        }

        if (final_frame) {
            final_found = true;
        }
    }

    closedir(dir);

    if (count == 0 || final_found != has_final) {
        ok = false;
    }

    if (ok) {
        ok = SyncDirectory(destination);
    }

    if (!ok) {
        RemoveProtectedFrames(destination);
    }

    return ok;
}

bool IsValidState(const std::string& state) {'''
)


replace_once(
    """    bool ok =
        AtomicWrite(
            staging + "/job.json",""",
    """    bool ok =
        ProtectFrames(
            picture_path,
            staging + "/frames",
            has_final
        )
        && AtomicWrite(
            staging + "/job.json","""
)


replace_once(
    """    if (!ok) {
        unlink((staging + "/job.json").c_str());""",
    """    if (!ok) {
        RemoveProtectedFrames(staging + "/frames");
        unlink((staging + "/job.json").c_str());"""
)


replace_once(
    """    if (ok) {
        ok = rename(
            staging.c_str(),""",
    """    if (ok) {
        ok = SyncDirectory(staging);
    }

    if (ok) {
        ok = rename(
            staging.c_str(),"""
)


if backup.exists():
    raise RuntimeError("Backup already exists")

shutil.copy2(source, backup)

fd, temporary = tempfile.mkstemp(
    prefix=".offload_queue_",
    dir=str(source.parent)
)

try:
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(text)
        output.flush()
        os.fsync(output.fileno())

    shutil.copymode(source, temporary)
    os.replace(temporary, source)

finally:
    if os.path.exists(temporary):
        os.unlink(temporary)

print("Frame protection integrated successfully")
print("Source:", source)
print("Backup:", backup)
