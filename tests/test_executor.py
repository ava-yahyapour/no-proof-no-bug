from verification.executor import DockerExecutor


def test_result_classification() -> None:
    assert DockerExecutor.classify(0, "", "", {}) == "passed"
    assert DockerExecutor.classify(124, "", "", {}) == "timeout"
    assert DockerExecutor.classify(137, "", "", {}) == "infra_error"
    assert (
        DockerExecutor.classify(
            1,
            "",
            "",
            {
                "events": [
                    {
                        "phase": "call",
                        "exception_type": "AssertionError",
                        "path": "/work/test_review.py",
                    }
                ]
            },
        )
        == "failed"
    )
    assert (
        DockerExecutor.classify(
            1,
            "",
            "",
            {
                "events": [
                    {
                        "phase": "setup",
                        "exception_type": "ModuleNotFoundError",
                        "path": "/work/test_review.py",
                    }
                ]
            },
        )
        == "broken_test"
    )
    assert (
        DockerExecutor.classify(
            1,
            "",
            "",
            {
                "events": [
                    {
                        "phase": "call",
                        "exception_type": "ValueError",
                        "path": "/work/pkg/core.py",
                    }
                ]
            },
        )
        == "crashed"
    )


def test_collection_failure_is_broken_test() -> None:
    evidence = {
        "events": [
            {
                "phase": "collection",
                "exception_type": "CollectionError",
                "path": "/work/test_review.py",
            }
        ]
    }
    assert DockerExecutor.classify(2, "", "", evidence) == "broken_test"


def test_docker_command_has_safety_and_writable_cache_environment(tmp_path) -> None:
    executor = DockerExecutor.__new__(DockerExecutor)
    executor.memory_limit = "2g"
    command = executor._base_docker_command("fixture:latest", tmp_path)

    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--read-only")] == "--read-only"
    assert "HOME=/tmp" in command
    assert "XDG_CACHE_HOME=/tmp/.cache" in command
    assert "PYTHONPYCACHEPREFIX=/tmp/pycache" in command
