
#include "offload_queue.h"
#include "storage_policy.h"
#include "json.hpp"

#include <openssl/sha.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <sys/types.h>
#include <unistd.h>
#include <fcntl.h>

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using Json = nlohmann::json;
using znp::OffloadJob;
using znp::OffloadQueue;

namespace {

const std::string ROOT =
    "/opt/usr/cc2-timelapse-queue";

const std::string VIDEO_ROOT =
    "/opt/usr/video";

const uint64_t MAX_VIDEO_SIZE =
    1024ULL * 1024ULL * 1024ULL;

void Require(bool condition,
             const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

bool ValidHex(const std::string& value) {
    if (value.size() != 64) {
        return false;
    }

    for (char c : value) {
        if (!((c >= '0' && c <= '9')
            || (c >= 'a' && c <= 'f'))) {
            return false;
        }
    }

    return true;
}

std::string HexDigest(const unsigned char* digest) {
    const char* hex = "0123456789abcdef";

    std::string result;

    for (size_t i = 0; i < SHA256_DIGEST_LENGTH; ++i) {
        result.push_back(hex[digest[i] >> 4]);
        result.push_back(hex[digest[i] & 15]);
    }

    return result;
}

class FileDescriptor {
public:
    explicit FileDescriptor(int fd) : fd_(fd) {}

    ~FileDescriptor() {
        if (fd_ >= 0) {
            close(fd_);
        }
    }

    int get() const {
        return fd_;
    }

    FileDescriptor(const FileDescriptor&) = delete;
    FileDescriptor& operator=(const FileDescriptor&) = delete;

private:
    int fd_;
};

class TemporaryFile {
public:
    explicit TemporaryFile(const std::string& pattern)
        : fd_(-1) {

        std::vector<char> buffer(
            pattern.begin(),
            pattern.end()
        );

        buffer.push_back('\0');

        fd_ = mkstemp(buffer.data());

        Require(fd_ >= 0, "Cannot create temporary file");

        path_ = buffer.data();
    }

    ~TemporaryFile() {
        if (fd_ >= 0) {
            close(fd_);
        }

        if (!path_.empty()) {
            unlink(path_.c_str());
        }
    }

    int fd() const {
        return fd_;
    }

    const std::string& path() const {
        return path_;
    }

    TemporaryFile(const TemporaryFile&) = delete;
    TemporaryFile& operator=(const TemporaryFile&) = delete;

private:
    int fd_;
    std::string path_;
};

void WriteAll(int fd,
              const void* data,
              size_t length) {

    const char* bytes =
        static_cast<const char*>(data);

    while (length > 0) {
        ssize_t written = write(fd, bytes, length);

        if (written < 0 && errno == EINTR) {
            continue;
        }

        Require(written > 0, "Write failed");

        bytes += written;
        length -= static_cast<size_t>(written);
    }
}

void SyncDirectory(const std::string& path) {
    FileDescriptor fd(
        open(
            path.c_str(),
            O_RDONLY | O_DIRECTORY | O_NOFOLLOW
        )
    );

    Require(fd.get() >= 0, "Cannot open directory");

    Require(
        fsync(fd.get()) == 0,
        "Directory sync failed"
    );
}

void AtomicWrite(const std::string& path,
                 const std::string& content) {

    TemporaryFile temp(path + ".tmp.XXXXXX");

    WriteAll(
        temp.fd(),
        content.data(),
        content.size()
    );

    Require(
        fsync(temp.fd()) == 0,
        "File sync failed"
    );

    Require(
        rename(temp.path().c_str(), path.c_str()) == 0,
        "Atomic rename failed"
    );

    SyncDirectory(
        path.substr(0, path.find_last_of('/'))
    );
}

std::string JobPath(const std::string& id) {
    Require(ValidHex(id), "Invalid job ID");

    return ROOT + "/" + id;
}

OffloadJob LoadJob(const std::string& id) {
    Require(ValidHex(id), "Invalid job ID");

    OffloadJob job;

    Require(
        OffloadQueue::ReadJob(id, job),
        "Job unavailable or invalid"
    );

    return job;
}

void RequireProcessing(const OffloadJob& job) {
    Require(
        job.state == "processing",
        "Job is not processing"
    );
}

Json JobJson(const OffloadJob& job) {
    Json result;

    result["id"] = job.id;
    result["video_name"] = job.video_name;
    result["state"] = job.state;
    result["width"] = job.width;
    result["height"] = job.height;
    result["fps"] = job.fps;
    result["progress"] = job.progress;
    result["has_final_frame"] = job.has_final_frame;
    result["final_hold_seconds"] = job.final_hold_seconds;
    result["video_size"] = job.video_size;
    result["sha256"] = job.sha256;
    result["error"] = job.error;

    return result;
}

void PrintJson(const Json& value) {
    std::cout << value.dump() << std::endl;
}

void PrintOK() {
    Json result;
    result["ok"] = true;
    PrintJson(result);
}

uint64_t ParseSize(const std::string& value) {
    Require(!value.empty(), "Missing video size");

    uint64_t result = 0;

    for (char c : value) {
        Require(
            c >= '0' && c <= '9',
            "Invalid video size"
        );

        const unsigned int digit = c - '0';

        Require(
            result <= (MAX_VIDEO_SIZE - digit) / 10,
            "Video exceeds size limit"
        );

        result = result * 10 + digit;
    }

    Require(
        result > 0 && result <= MAX_VIDEO_SIZE,
        "Invalid video size"
    );

    return result;
}

std::string HashExistingFile(
    const std::string& path,
    uint64_t expected_size) {

    FileDescriptor fd(
        open(
            path.c_str(),
            O_RDONLY | O_NOFOLLOW | O_NONBLOCK
        )
    );

    Require(fd.get() >= 0, "Cannot open existing video");

    struct stat st {};

    Require(
        fstat(fd.get(), &st) == 0
        && S_ISREG(st.st_mode)
        && st.st_size > 0
        && static_cast<uint64_t>(st.st_size) == expected_size,
        "Existing video size mismatch"
    );

    SHA256_CTX sha;
    SHA256_Init(&sha);

    unsigned char buffer[65536];

    uint64_t total = 0;

    while (true) {
        ssize_t count = read(
            fd.get(),
            buffer,
            sizeof(buffer)
        );

        if (count < 0 && errno == EINTR) {
            continue;
        }

        Require(count >= 0, "Video read failed");

        if (count == 0) {
            break;
        }

        total += static_cast<uint64_t>(count);

        Require(
            total <= expected_size,
            "Existing video changed"
        );

        SHA256_Update(&sha, buffer, count);
    }

    Require(total == expected_size, "Video size mismatch");

    unsigned char digest[SHA256_DIGEST_LENGTH];

    SHA256_Final(digest, &sha);

    return HexDigest(digest);
}

void ListJobs() {
    Json result = Json::array();

    auto jobs = OffloadQueue::ListJobs();

    std::sort(
        jobs.begin(),
        jobs.end(),
        [](const OffloadJob& a, const OffloadJob& b) {
            return a.id < b.id;
        }
    );

    for (const auto& job : jobs) {
        result.push_back(JobJson(job));
    }

    PrintJson(result);
}

void ClaimJob(const std::string& id) {
    OffloadJob job = LoadJob(id);

    Require(
        job.state == "pending"
        || job.state == "processing",
        "Job cannot be claimed"
    );

    if (job.state == "pending") {
        AtomicWrite(JobPath(id) + "/progress", "0");

        AtomicWrite(
            JobPath(id) + "/state",
            "processing"
        );
    }

    PrintJson(JobJson(LoadJob(id)));
}

void FetchFrames(const std::string& id) {
    OffloadJob job = LoadJob(id);

    RequireProcessing(job);

    const std::string frames =
        JobPath(id) + "/frames";

    struct stat st {};

    Require(
        lstat(frames.c_str(), &st) == 0
        && S_ISDIR(st.st_mode)
        && st.st_uid == geteuid()
        && (st.st_mode & 0777) == 0700,
        "Protected frames unavailable"
    );

    // Streaming tar direttamente verso SSH.
    // Nessun archivio temporaneo nella RAM.

    execl(
        "/bin/tar",
        "tar",
        "-cf",
        "-",
        "-C",
        frames.c_str(),
        ".",
        static_cast<char*>(nullptr)
    );

    throw std::runtime_error("Cannot start tar");
}

void UpdateProgress(const std::string& id,
                    const std::string& value) {

    OffloadJob job = LoadJob(id);

    RequireProcessing(job);

    size_t parsed = 0;

    float progress = std::stof(value, &parsed);

    Require(
        parsed == value.size()
        && std::isfinite(progress)
        && progress >= 0.0f
        && progress <= 100.0f,
        "Invalid progress"
    );

    progress = std::max(job.progress, progress);

    AtomicWrite(
        JobPath(id) + "/progress",
        std::to_string(progress)
    );

    PrintOK();
}

void PublishResult(const OffloadJob& job, uint64_t expected_size,
                   const std::string& expected_hash) {
    const std::string& id = job.id;
    Json result;

    result["video_path"] = job.video_path;
    result["video_size"] = expected_size;
    result["sha256"] = expected_hash;

    const std::string path = JobPath(id);

    AtomicWrite(
        path + "/result.json",
        result.dump(2)
    );

    AtomicWrite(
        path + "/progress",
        "100"
    );

    // Lo stato viene pubblicato per ultimo.

    AtomicWrite(
        path + "/state",
        "completed"
    );

    PrintJson(JobJson(LoadJob(id)));
}

// Recover a publication interrupted after link/fsync but before state commit.
// Never rewrite the MP4; require the worker's independently stored digest.
void RecoverUpload(const std::string& id, const std::string& size_text,
                   const std::string& expected_hash) {
    OffloadJob job = LoadJob(id);
    Require(job.state == "processing" || job.state == "completed",
            "Job cannot recover video");
    Require(ValidHex(expected_hash), "Invalid SHA-256");
    const uint64_t expected_size = ParseSize(size_text);
    Require(HashExistingFile(job.video_path, expected_size) == expected_hash,
            "Existing video SHA-256 mismatch");
    if (job.state == "completed") {
        Require(job.sha256 == expected_hash && job.video_size == expected_size,
                "Completed metadata mismatch");
        PrintJson(JobJson(job));
        return;
    }
    // Reserve room only for metadata, not a second full MP4.
    Require(znp::storage::CanWrite(ROOT, 65536), "Insufficient metadata reserve");
    SyncDirectory(VIDEO_ROOT);
    PublishResult(job, expected_size, expected_hash);
}

void UploadVideo(const std::string& id,
                 const std::string& size_text,
                 const std::string& expected_hash) {

    OffloadJob job = LoadJob(id);

    Require(
        job.state == "processing"
        || job.state == "completed",
        "Job cannot receive video"
    );

    Require(
        ValidHex(expected_hash),
        "Invalid SHA-256"
    );

    const uint64_t expected_size =
        ParseSize(size_text);

    Require(znp::storage::CanWrite(VIDEO_ROOT, expected_size),
            "Insufficient video storage reserve");

    // File temporaneo sul disco persistente.

    TemporaryFile temp(
        VIDEO_ROOT + "/.cc2-upload-" + id + ".XXXXXX"
    );

    SHA256_CTX sha;

    SHA256_Init(&sha);

    unsigned char buffer[65536];

    uint64_t total = 0;

    while (true) {
        ssize_t count = read(
            STDIN_FILENO,
            buffer,
            sizeof(buffer)
        );

        if (count < 0 && errno == EINTR) {
            continue;
        }

        Require(count >= 0, "Upload read failed");

        if (count == 0) {
            break;
        }

        Require(
            static_cast<uint64_t>(count)
                <= expected_size - total,
            "Upload exceeds declared size"
        );

        WriteAll(temp.fd(), buffer, count);

        SHA256_Update(&sha, buffer, count);

        total += static_cast<uint64_t>(count);
    }

    Require(
        total == expected_size,
        "Incomplete upload"
    );

    unsigned char digest[SHA256_DIGEST_LENGTH];

    SHA256_Final(digest, &sha);

    Require(
        HexDigest(digest) == expected_hash,
        "SHA-256 mismatch"
    );

    Require(
        fchmod(temp.fd(), 0644) == 0,
        "Cannot set video permissions"
    );

    Require(
        fsync(temp.fd()) == 0,
        "Video sync failed"
    );

    // Pubblicazione senza sovrascrivere
    // un video eventualmente gia esistente.

    if (link(
            temp.path().c_str(),
            job.video_path.c_str()) != 0) {

        Require(
            errno == EEXIST,
            "Video publication failed"
        );

        Require(
            HashExistingFile(
                job.video_path,
                expected_size
            ) == expected_hash,
            "Conflicting video already exists"
        );
    }

    SyncDirectory(VIDEO_ROOT);

    PublishResult(job, expected_size, expected_hash);
}

void FailJob(const std::string& id) {
    OffloadJob job = LoadJob(id);

    RequireProcessing(job);

    AtomicWrite(
        JobPath(id) + "/error",
        "Worker processing failed"
    );

    AtomicWrite(
        JobPath(id) + "/state",
        "failed"
    );

    PrintOK();
}

void RetryJob(const std::string& id) {
    OffloadJob job = LoadJob(id);

    Require(
        job.state == "processing",
        "Only interrupted processing can be retried"
    );

    AtomicWrite(
        JobPath(id) + "/progress",
        "0"
    );

    AtomicWrite(
        JobPath(id) + "/state",
        "pending"
    );

    PrintOK();
}

} // namespace

int main() {
    try {
        umask(0077);

        Require(
            OffloadQueue::Initialize(),
            "Queue unavailable"
        );

        const char* original =
            std::getenv("SSH_ORIGINAL_COMMAND");

        Require(
            original != nullptr,
            "SSH command required"
        );

        const std::string command(original);

        Require(
            !command.empty() && command.size() <= 256,
            "Invalid command length"
        );

        std::istringstream input(command);

        std::vector<std::string> args;

        std::string argument;

        while (input >> argument) {
            args.push_back(argument);
        }

        Require(!args.empty(), "Missing command");

        FileDescriptor lock(
            open(
                (ROOT + "/worker.lock").c_str(),
                O_CREAT | O_RDWR | O_NOFOLLOW,
                0600
            )
        );

        Require(
            lock.get() >= 0,
            "Cannot open worker lock"
        );

        Require(
            flock(lock.get(), LOCK_EX | LOCK_NB) == 0,
            "Another helper operation is active"
        );

        const std::string& action = args[0];

        if (action == "list" && args.size() == 1) {
            ListJobs();

        } else if (action == "status" && args.size() == 2) {
            PrintJson(JobJson(LoadJob(args[1])));

        } else if (action == "claim" && args.size() == 2) {
            ClaimJob(args[1]);

        } else if (action == "fetch" && args.size() == 2) {
            FetchFrames(args[1]);

        } else if (action == "progress" && args.size() == 3) {
            UpdateProgress(args[1], args[2]);

        } else if (action == "upload" && args.size() == 4) {
            UploadVideo(args[1], args[2], args[3]);

        } else if (action == "recover_upload" && args.size() == 4) {
            RecoverUpload(args[1], args[2], args[3]);

        } else if (action == "ack_backup" && args.size() == 4) {
            Require(OffloadQueue::AcknowledgeBackup(args[1], args[2], args[3]),
                    "Backup receipt does not match completed video");
            PrintOK();

        } else if (action == "fail" && args.size() == 2) {
            FailJob(args[1]);

        } else if (action == "retry" && args.size() == 2) {
            RetryJob(args[1]);

        } else {
            throw std::runtime_error(
                "Unsupported command or arguments"
            );
        }

        return 0;

    } catch (const std::exception& e) {
        std::cerr << "ERROR: " << e.what() << std::endl;

        return 1;
    }
}
