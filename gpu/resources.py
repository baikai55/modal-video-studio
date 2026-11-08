"""Explicit worker resources and best-effort container diagnostics.

cgroup CPU time adds up all tasks in the container, including Comfy and ffmpeg.
Dividing it by elapsed time gives Linux logical-CPU (vCPU) equivalents, not
Modal physical cores. These samples are neither billable usage nor exact peaks.
"""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping


@dataclass(frozen=True)
class WorkerResources:
    gpu: str = "L40S"
    cpu_cores: float = 4.0
    memory_mib: int = 65536

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "WorkerResources":
        env = os.environ if env is None else env
        gpu = env.get("MODAL_GPU_TYPE", "L40S")
        if gpu not in {"L40S", "A100-80GB"}:
            raise ValueError("MODAL_GPU_TYPE 必须是 L40S 或 A100-80GB")
        try:
            cpu = float(env.get("MODAL_GPU_CPU_CORES", "4"))
            memory = int(env.get("MODAL_GPU_MEMORY_MIB", "65536"))
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("GPU worker CPU/内存资源格式无效") from exc
        if not math.isfinite(cpu) or not 0.125 <= cpu <= 32:
            raise ValueError("MODAL_GPU_CPU_CORES 必须介于 0.125 和 32 之间")
        if not 16384 <= memory <= 131072:
            raise ValueError("MODAL_GPU_MEMORY_MIB 必须是 16384–131072 MiB 的整数")
        return cls(gpu, cpu, memory)

    def environment(self) -> dict[str, str]:
        return {"MODAL_GPU_TYPE": self.gpu, "MODAL_GPU_CPU_CORES": str(self.cpu_cores),
                "MODAL_GPU_MEMORY_MIB": str(self.memory_mib)}


@dataclass(frozen=True)
class WorkerRuntime:
    """Named, fixed Comfy runtime choices; never accept arbitrary shell flags."""

    name: str = "default"

    @classmethod
    def from_env(cls, resources: WorkerResources, env: Mapping[str, str] | None = None) -> "WorkerRuntime":
        env = os.environ if env is None else env
        name = env.get("MODAL_H3_RUNTIME", "default")
        if name not in {"default", "a100-resident"}:
            raise ValueError("MODAL_H3_RUNTIME 必须是 default 或 a100-resident")
        if name == "a100-resident" and resources.gpu != "A100-80GB":
            raise ValueError("a100-resident 仅允许 A100-80GB")
        return cls(name)

    @property
    def comfy_flags(self) -> tuple[str, ...]:
        # At the pinned Comfy commit, highvram also disables dynamic VRAM.
        # Keep the existing quantized weights and CPU offload for text encoders;
        # gpu-only would change that policy and is deliberately not included.
        return ("--highvram",) if self.name == "a100-resident" else ()

    def environment(self) -> dict[str, str]:
        return {"MODAL_H3_RUNTIME": self.name}


class CgroupReader:
    """Read the cgroup visible to this container, supporting Linux v2 and v1."""

    def __init__(self, root: Path = Path("/sys/fs/cgroup"),
                 membership: Path = Path("/proc/self/cgroup")):
        self.cpu_path: Path | None = None
        self.memory_path: Path | None = None
        self.version: str | None = None
        try:
            entries = [line.split(":", 2) for line in membership.read_text().splitlines()]
        except OSError:
            entries = []
        unified = next((parts[2] for parts in entries if len(parts) == 3 and parts[0] == "0" and not parts[1]), "/")
        # In a cgroup namespace the membership is normally '/'. Where the full
        # hierarchy is mounted, use this process's subgroup before the root.
        for folder in self._folders(root, unified):
            if (folder / "cpu.stat").is_file() or (folder / "memory.current").is_file():
                self.cpu_path = folder / "cpu.stat"
                self.memory_path = folder / "memory.current"
                self.version = "v2"
                return
        for _, controllers, relative in (parts for parts in entries if len(parts) == 3):
            names = controllers.split(",")
            if "cpuacct" in names:
                for controller in (controllers, "cpuacct", "cpu,cpuacct", "cpu"):
                    for folder in self._folders(root / controller, relative):
                        if (folder / "cpuacct.usage").is_file():
                            self.cpu_path = folder / "cpuacct.usage"
                            self.version = "v1"
                            break
            if "memory" in names:
                for folder in self._folders(root / "memory", relative):
                    if (folder / "memory.usage_in_bytes").is_file():
                        self.memory_path = folder / "memory.usage_in_bytes"
                        self.version = "v1"
                        break

    @staticmethod
    def _folders(root: Path, relative: str) -> list[Path]:
        # Membership is kernel-provided, but don't walk above the mounted root.
        parts = Path(relative.lstrip("/")).parts
        subgroup = root.joinpath(*parts) if ".." not in parts else root
        return list(dict.fromkeys((subgroup, root)))

    @staticmethod
    def _integer(path: Path | None) -> int | None:
        if path is None:
            return None
        try:
            value = int(path.read_text().strip())
            return value if value >= 0 else None
        except (OSError, ValueError, OverflowError):
            return None

    def read(self) -> tuple[float | None, int | None]:
        cpu = None
        if self.version == "v2" and self.cpu_path is not None:
            try:
                data = dict(line.split() for line in self.cpu_path.read_text().splitlines())
                micros = int(data["usage_usec"])
                if micros >= 0:
                    cpu = micros / 1_000_000
            except (OSError, ValueError, KeyError, OverflowError):
                pass
        elif self.version == "v1":
            nanos = self._integer(self.cpu_path)
            if nanos is not None:
                cpu = nanos / 1_000_000_000
        return cpu, self._integer(self.memory_path)


class ContainerResourceSampler:
    """One-second CPU/memory observations; telemetry failure never fails a job.

The interval covers active worker execution between preflight/replay checking
and saving the result. It excludes platform startup, output commit and cleanup.
memory.current includes the cgroup's charged memory, such as file cache; this
is not process RSS, GPU VRAM, or the maximum between sampling instants.
"""

    def __init__(self, reader: CgroupReader | None = None,
                 clock: Callable[[], float] = time.monotonic, interval: float = 1.0):
        self.reader = reader
        self.clock = clock
        self.interval = interval
        self._event = threading.Event()
        self._thread: threading.Thread | None = None
        self._started: float | None = None
        self._baseline_cpu: float | None = None
        self._last_cpu: float | None = None
        self._last_cpu_at: float | None = None
        self._cpu_reset = False
        self._peak_cpu: float | None = None
        self._peak_memory: int | None = None
        self._samples = 0
        self._result: dict | None = None

    def start(self, *, background: bool = True) -> "ContainerResourceSampler":
        try:
            self.reader = self.reader or CgroupReader()
            self._started = self.clock()
            self.sample_once()
            self._baseline_cpu = self._last_cpu
            if background and self._samples:
                self._thread = threading.Thread(target=self._loop, name="resource-sampler", daemon=True)
                self._thread.start()
        except Exception:
            # Diagnostics must not change model execution or billing behavior.
            self._event.set()
            self._thread = None
        return self

    def _loop(self) -> None:
        while not self._event.wait(self.interval):
            self.sample_once()

    def sample_once(self) -> None:
        try:
            if self.reader is None:
                return
            cpu, memory = self.reader.read()
            stamp = self.clock()
            if cpu is not None:
                if self._last_cpu is not None and self._last_cpu_at is not None:
                    delta, duration = cpu - self._last_cpu, stamp - self._last_cpu_at
                    if delta < 0:
                        self._cpu_reset = True
                    elif duration >= self.interval / 2:
                        value = delta / duration
                        self._peak_cpu = max(self._peak_cpu or 0.0, value)
                self._last_cpu, self._last_cpu_at = cpu, stamp
            if memory is not None:
                self._peak_memory = max(self._peak_memory or 0, memory)
            if cpu is not None or memory is not None:
                self._samples += 1
        except Exception:
            pass

    def stop(self) -> dict:
        if self._result is not None:
            return dict(self._result)
        self._event.set()
        try:
            if self._thread is not None:
                self._thread.join(timeout=2)
            self.sample_once()
            elapsed = self.clock() - self._started if self._started is not None else 0
        except Exception:
            elapsed = 0
        result = {"available": self._samples > 0, "sample_count": self._samples,
                  "sample_interval_seconds": self.interval,
                  "sample_window_seconds": round(max(0.0, elapsed), 3),
                  "cgroup_version": self.reader.version if self.reader else None}
        if self._peak_memory is not None:
            result["sampled_peak_memory_bytes"] = self._peak_memory
        # Never use a stale final CPU reading against a longer wall interval.
        if (not self._cpu_reset and self._baseline_cpu is not None and self._last_cpu is not None
                and self._last_cpu_at is not None and self._started is not None):
            cpu_window = self._last_cpu_at - self._started
            if cpu_window > 0 and self._last_cpu >= self._baseline_cpu:
                cpu_seconds = self._last_cpu - self._baseline_cpu
                result.update(cpu_seconds=round(cpu_seconds, 3), cpu_window_seconds=round(cpu_window, 3),
                              average_vcpus=round(cpu_seconds / cpu_window, 3))
                if self._peak_cpu is not None:
                    result["sampled_peak_vcpus"] = round(self._peak_cpu, 3)
        self._result = result
        return dict(result)
