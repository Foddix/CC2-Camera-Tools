from pathlib import Path
import os
import shutil
import tempfile

import argparse

parser = argparse.ArgumentParser(description="Replay only on a disposable pre-integration export")
parser.add_argument("export", type=Path)
args = parser.parse_args()
root = args.export.resolve()
if (root / ".git").exists() or not (root / "elegoo/extras/ai_camera").is_dir():
    raise SystemExit("Expected a disposable source export without .git")
(root / "camera-backup").mkdir(mode=0o700, exist_ok=True)
source = root / "elegoo/extras/ai_camera/module/camera/ai_camera.cpp"
backup = root / "camera-backup/ai_camera-before-v4.cpp"

original = source.read_text(encoding="utf-8")
text = original

def replace_once(old, new):
    global text

    if text.count(old) != 1:
        raise RuntimeError(
            "Sorgente inatteso: " + old[:100]
        )

    text = text.replace(old, new, 1)


if "void AICamera<CameraT>::PollOffloadJobs()" in text:
    raise RuntimeError("V4 gia integrata")


# Include per la dimensione massima del video.

replace_once(
    '#include "video_encoder.h"',
    '#include "video_encoder.h"\n#include <limits>'
)


# Inizializzazione della coda prima del timer.

replace_once(
    "if (!camera_ || !camera_->IsReady()) return;",
    """if (!camera_ || !camera_->IsReady()) return;

        offload_ready_ = OffloadQueue::Initialize();

        if (offload_ready_) {
            SPDLOG_INFO("V4 offload queue initialized");
        } else {
            SPDLOG_ERROR("V4 offload queue unavailable");
        }"""
)


# Aggiunge il monitoraggio al timer esistente.

timer_end = """
}

template <typename CameraT>
void AICamera<CameraT>::RegisterRespondFun"""

replace_once(
    timer_end,
    """
    try {
        PollOffloadJobs();
    } catch (const std::exception& e) {
        SPDLOG_ERROR("Offload polling failed: {}", e.what());
    }
}

template <typename CameraT>
void AICamera<CameraT>::RegisterRespondFun"""
)


# Sostituzione integrale della funzione di composizione.

start_marker = """template <typename CameraT>
void AICamera<CameraT>::TimeLapseComposite("""

end_marker = "/*********************************************************** AiDetection"

if text.count(start_marker) != 1:
    raise RuntimeError("TimeLapseComposite non identificata")

if text.count(end_marker) != 1:
    raise RuntimeError("Fine TimeLapseComposite non identificata")

start = text.index(start_marker)
end = text.index(end_marker, start)

replacement = r'''
template <typename CameraT>
void AICamera<CameraT>::TimeLapseComposite(
    json &params,
    json &j_respond) {

    if (!camera_) {
        MessageCmdFailed(
            j_respond,
            "Composite_video",
            "NO Camera"
        );
        return;
    }

    if (!params.contains("video_name")
        || !params["video_name"].is_string()) {

        JsonParseInvalidRequest(j_respond);
        return;
    }

    std::lock_guard<std::mutex> lock(offload_mutex_);

    if (!offload_ready_) {
        offload_ready_ = OffloadQueue::Initialize();
    }

    if (!offload_ready_) {
        MessageCmdFailed(
            j_respond,
            "Composite_video",
            "Offload queue unavailable"
        );
        return;
    }

    const std::string video_dir =
        params["video_name"].get<std::string>();

    OffloadJob job;

    if (!OffloadQueue::Enqueue(
            video_dir,
            CAMERA_FARME_WIDTH,
            CAMERA_FARME_HIGHT,
            VIDEO_FPS,
            job)) {

        MessageCmdFailed(
            j_respond,
            "Composite_video",
            "Unable to enqueue timelapse"
        );
        return;
    }

    if (job.state == "failed") {
        MessageCmdFailed(
            j_respond,
            "Composite_video",
            "Offload job failed"
        );
        return;
    }

    SPDLOG_INFO(
        "Timelapse queued: {} state={}",
        job.id,
        job.state
    );

    MessageCmdSuccess(
        j_respond,
        "Composite_video"
    );
}


template <typename CameraT>
void AICamera<CameraT>::PollOffloadJobs() {

    std::lock_guard<std::mutex> lock(offload_mutex_);

    if (!respond_msg_) {
        return;
    }

    if (!offload_ready_) {
        offload_ready_ = OffloadQueue::Initialize();

        if (!offload_ready_) {
            return;
        }
    }

    const auto jobs = OffloadQueue::ListJobs();

    if (jobs.empty()) {
        return;
    }

    const OffloadJob* selected = nullptr;

    // Mantiene lo stesso lavoro fino al termine.

    for (const auto& job : jobs) {
        if (offload_started_jobs_.count(job.id)) {
            selected = &job;
            break;
        }
    }

    if (!selected) {
        offload_started_jobs_.clear();
        offload_last_progress_.clear();

        // Priorita ai lavori gia in elaborazione.

        for (const auto& job : jobs) {
            if (job.state == "processing") {
                selected = &job;
                break;
            }
        }
    }

    if (!selected) {
        for (const auto& job : jobs) {
            if (job.state == "completed"
                || job.state == "failed") {

                selected = &job;
                break;
            }
        }
    }

    // Nessuna notifica di composizione mentre
    // il lavoro attende la disponibilita del PC.

    if (!selected) {
        return;
    }

    const OffloadJob& job = *selected;

    if (!offload_started_jobs_.count(job.id)) {
        json status;

        MessageCompositeVideoStart(
            status,
            job.video_name
        );

        if (!respond_msg_(MessageParseString(status))) {
            return;
        }

        offload_started_jobs_.insert(job.id);
        offload_last_progress_[job.id] = -1.0f;
    }

    if (job.state == "processing") {
        const float previous =
            offload_last_progress_[job.id];

        if (job.progress > previous) {
            json status;

            MessageCompositeVideoProcess(
                status,
                job.progress
            );

            if (respond_msg_(MessageParseString(status))) {
                offload_last_progress_[job.id] =
                    job.progress;
            }
        }

        return;
    }

    if (job.state == "pending") {
        return;
    }

    json status;

    if (job.state == "completed") {

        if (job.video_size >
            std::numeric_limits<uint32_t>::max()) {

            SPDLOG_ERROR(
                "Offload video exceeds protocol size limit"
            );

            MessageCompositeVideoFailed(
                status,
                job.video_name
            );

        } else {

            MessageCompositeVideoFinish(
                status,
                job.video_name,
                job.video_path,
                static_cast<uint32_t>(job.video_size)
            );
        }

    } else if (job.state == "failed") {

        MessageCompositeVideoFailed(
            status,
            job.video_name
        );

    } else {
        return;
    }

    if (!respond_msg_(MessageParseString(status))) {
        return;
    }

    if (!OffloadQueue::MarkNotified(job.id)) {
        SPDLOG_WARN(
            "Unable to persist notification: {}",
            job.id
        );
        return;
    }

    offload_started_jobs_.erase(job.id);
    offload_last_progress_.erase(job.id);

    SPDLOG_INFO(
        "Offload job notified: {} state={}",
        job.id,
        job.state
    );
}


'''

text = text[:start] + replacement + text[end:]


# Rimuove la registrazione delle credenziali RTC
# nei log senza alterare la connessione.

lines = text.splitlines(keepends=True)

text = "".join(
    line for line in lines
    if not (
        "SPDLOG_INFO" in line
        and "appid:" in line
        and "token:" in line
    )
)


# Verifiche prima della scrittura.

if text.count("void AICamera<CameraT>::PollOffloadJobs()") != 1:
    raise RuntimeError("Errore nella generazione del polling")

if "encoder->encode_from_directory" in text:
    raise RuntimeError("Codifica locale ancora presente")

if "/tmp/pic_link" in text:
    raise RuntimeError("Vecchio collegamento JPEG ancora presente")

if backup.exists():
    raise RuntimeError(
        "Backup gia esistente: operazione interrotta"
    )

shutil.copy2(source, backup)

fd, temporary = tempfile.mkstemp(
    prefix=".ai_camera_v4_",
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

print("V4 integration completed")
print("Source:", source)
print("Backup:", backup)
print("Original lines:", len(original.splitlines()))
print("Updated lines:", len(text.splitlines()))
