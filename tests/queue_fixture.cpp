// Test-only adapter for the two operations normally called by the camera.
// The Python harness links this against a temporary, redirected queue.
#ifndef CC2_TEST_QUEUE
#error "Run tests/test_helper.py to build this fixture"
#endif

#include "offload_queue.h"

#include <iostream>
#include <string>

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    const std::string action(argv[1]);
    if (action == "enqueue") {
        znp::OffloadJob job;
        if (!znp::OffloadQueue::Enqueue(argv[2], 1280, 720, 30, job)) return 1;
        std::cout << job.id << std::endl;
        return 0;
    }
    if (action == "gc" || action == "audit" || action == "gc-one") {
        std::cout << znp::OffloadQueue::ReclaimCompletedFrames(action == "audit", action == "gc-one" ? 1 : 128, false) << std::endl;
        return 0;
    }
    if (action == "notify") {
        return znp::OffloadQueue::MarkNotified(argv[2]) ? 0 : 1;
    }
    return 2;
}
