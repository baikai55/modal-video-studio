from pathlib import Path

import pytest

from gpu.resources import CgroupReader, ContainerResourceSampler, WorkerResources, WorkerRuntime


def test_default_resources_and_explicit_a100_cpu_reduction():
    assert WorkerResources.from_env({}) == WorkerResources("L40S", 4, 65536)
    config = WorkerResources.from_env({"MODAL_GPU_TYPE": "A100-80GB", "MODAL_GPU_CPU_CORES": "4",
                                       "MODAL_GPU_MEMORY_MIB": "65536"})
    assert config == WorkerResources("A100-80GB", 4, 65536)
    assert WorkerResources.from_env(config.environment()) == config


@pytest.mark.parametrize("key,value", [
    ("MODAL_GPU_TYPE", "A100"), ("MODAL_GPU_TYPE", "H100"),
    ("MODAL_GPU_CPU_CORES", "nan"), ("MODAL_GPU_CPU_CORES", "inf"),
    ("MODAL_GPU_CPU_CORES", "0"), ("MODAL_GPU_CPU_CORES", "33"),
    ("MODAL_GPU_MEMORY_MIB", "65536.5"), ("MODAL_GPU_MEMORY_MIB", "0"),
    ("MODAL_GPU_MEMORY_MIB", "262144"),
])
def test_unsupported_or_unbounded_resources_are_rejected(key, value):
    with pytest.raises(ValueError):
        WorkerResources.from_env({key: value})


@pytest.mark.parametrize("gpu", ["L40S", "A100-80GB"])
def test_default_runtime_does_not_change_worker_resources(gpu):
    resources = WorkerResources(gpu, 4, 65536)
    runtime = WorkerRuntime.from_env(resources, {})
    assert runtime.name == "default"
    assert runtime.comfy_flags == ()
    assert resources == WorkerResources(gpu, 4, 65536)
    assert WorkerRuntime.from_env(resources, runtime.environment()) == runtime


@pytest.mark.parametrize("cpu", [4, 8])
def test_resident_runtime_preserves_explicit_cpu_and_memory(cpu):
    resources = WorkerResources("A100-80GB", cpu, 65536)
    runtime = WorkerRuntime.from_env(resources, {"MODAL_H3_RUNTIME": "a100-resident"})
    assert runtime.comfy_flags == ("--highvram",)
    assert resources == WorkerResources("A100-80GB", cpu, 65536)
    assert WorkerRuntime.from_env(resources, runtime.environment()) == runtime


@pytest.mark.parametrize("gpu,runtime", [("L40S", "a100-resident"), ("A100-80GB", "--gpu-only")])
def test_runtime_rejects_incompatible_gpu_and_arbitrary_flags(gpu, runtime):
    with pytest.raises(ValueError):
        WorkerRuntime.from_env(WorkerResources(gpu), {"MODAL_H3_RUNTIME": runtime})


def v2_reader(tmp_path):
    membership = tmp_path / "membership"
    membership.write_text("0::/job\n")
    (tmp_path / "job").mkdir()
    (tmp_path / "job/cpu.stat").write_text("usage_usec 10000000\nuser_usec 6000000\nsystem_usec 4000000\n")
    (tmp_path / "job/memory.current").write_text("4096")
    # A mounted parent also has counters. Never use those instead of /job.
    (tmp_path / "cpu.stat").write_text("usage_usec 999000000\n")
    return CgroupReader(tmp_path, membership)


def test_v2_uses_current_subgroup_and_cpu_units(tmp_path):
    reader = v2_reader(tmp_path)
    assert reader.version == "v2"
    assert reader.read() == (10.0, 4096)


def test_v1_nanoseconds_and_memory_controller(tmp_path):
    (tmp_path / "cpu,cpuacct/task").mkdir(parents=True)
    (tmp_path / "memory/task").mkdir(parents=True)
    (tmp_path / "cpu,cpuacct/task/cpuacct.usage").write_text("2500000000")
    (tmp_path / "memory/task/memory.usage_in_bytes").write_text("100000")
    membership = tmp_path / "membership"
    membership.write_text("5:cpu,cpuacct:/task\n4:memory:/task\n")
    reader = CgroupReader(tmp_path, membership)
    assert reader.version == "v1"
    assert reader.read() == (2.5, 100000)


def test_missing_or_malformed_cgroups_are_not_zero_usage_claims(tmp_path):
    reader = CgroupReader(tmp_path, tmp_path / "missing")
    sampler = ContainerResourceSampler(reader).start(background=False)
    assert sampler.stop()["available"] is False
    assert "average_vcpus" not in sampler.stop()
    reader = v2_reader(tmp_path)
    (tmp_path / "job/cpu.stat").write_text("usage_usec broken\n")
    (tmp_path / "job/memory.current").write_text("max")
    assert reader.read() == (None, None)


def test_aggregate_cpu_delta_and_sampled_memory_peak(tmp_path):
    reader = v2_reader(tmp_path)
    stamp = [100.0]
    sampler = ContainerResourceSampler(reader, clock=lambda: stamp[0]).start(background=False)
    stamp[0] = 101
    (tmp_path / "job/cpu.stat").write_text("usage_usec 16000000\n")
    (tmp_path / "job/memory.current").write_text("8192")
    sampler.sample_once()
    stamp[0] = 104
    (tmp_path / "job/cpu.stat").write_text("usage_usec 26000000\n")
    (tmp_path / "job/memory.current").write_text("2048")
    result = sampler.stop()
    assert result["cpu_seconds"] == 16  # All container tasks, not one process.
    assert result["average_vcpus"] == 4  # Not 4 Modal physical billing cores.
    assert result["sampled_peak_vcpus"] == 6
    assert result["sampled_peak_memory_bytes"] == 8192
    assert result["sample_window_seconds"] == 4
    assert sampler.stop() == result  # Finalization is safe from both return/finally.


def test_reset_counter_is_not_reported_as_valid_cpu_utilization(tmp_path):
    reader = v2_reader(tmp_path)
    stamp = [100.0]
    sampler = ContainerResourceSampler(reader, clock=lambda: stamp[0]).start(background=False)
    stamp[0] = 102
    (tmp_path / "job/cpu.stat").write_text("usage_usec 3000000\n")
    result = sampler.stop()
    assert "cpu_seconds" not in result
    assert "average_vcpus" not in result
    assert result["sampled_peak_memory_bytes"] == 4096


def test_short_tail_is_not_misreported_as_a_cpu_peak(tmp_path):
    reader = v2_reader(tmp_path)
    stamp = [100.0]
    sampler = ContainerResourceSampler(reader, clock=lambda: stamp[0]).start(background=False)
    stamp[0] = 101
    (tmp_path / "job/cpu.stat").write_text("usage_usec 12000000\n")
    sampler.sample_once()
    stamp[0] = 101.005
    (tmp_path / "job/cpu.stat").write_text("usage_usec 12100000\n")
    assert sampler.stop()["sampled_peak_vcpus"] == 2


def test_reader_failure_is_best_effort_and_does_not_raise():
    class Unavailable:
        version = None

        def read(self):
            raise PermissionError("unavailable")

    sampler = ContainerResourceSampler(Unavailable()).start()
    assert sampler.stop()["available"] is False
