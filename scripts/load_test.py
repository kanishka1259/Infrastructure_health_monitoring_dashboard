"""Synthetic load generator to verify CPU/memory monitoring and threshold alerting."""

from __future__ import annotations

import argparse
import multiprocessing
import time


def _cpu_worker(duration: float) -> None:
    end = time.monotonic() + duration
    x = 0.0
    while time.monotonic() < end:
        x = (x + 1.0) * 1.000001
        if x > 1e12:
            x = 0.0


def run_cpu_stress(workers: int, duration: float) -> None:
    print(f"Starting CPU load test: {workers} worker(s) for {duration:.0f}s...")
    procs = [multiprocessing.Process(target=_cpu_worker, args=(duration,)) for _ in range(workers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    print("CPU load test completed.")


def run_memory_stress(megabytes: int, duration: float) -> None:
    print(f"Allocating ~{megabytes} MB of memory for {duration:.0f}s...")
    block = bytearray(megabytes * 1024 * 1024)
    # Touch pages so OS actually commits them
    for i in range(0, len(block), 4096):
        block[i] = 1
    time.sleep(duration)
    del block
    print("Memory load test completed.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate CPU or memory load to test infrastructure alerts.")
    parser.add_argument("--cpu-workers", type=int, default=0, help="Number of CPU burn worker processes")
    parser.add_argument("--memory-mb", type=int, default=0, help="Memory to allocate in MB")
    parser.add_argument("--duration", type=float, default=30.0, help="Duration in seconds (default: 30)")
    args = parser.parse_args()

    if args.cpu_workers <= 0 and args.memory_mb <= 0:
        parser.error("Specify at least one of --cpu-workers or --memory-mb.")

    if args.memory_mb > 0 and args.cpu_workers > 0:
        mem_proc = multiprocessing.Process(target=run_memory_stress, args=(args.memory_mb, args.duration))
        mem_proc.start()
        run_cpu_stress(args.cpu_workers, args.duration)
        mem_proc.join()
    elif args.cpu_workers > 0:
        run_cpu_stress(args.cpu_workers, args.duration)
    else:
        run_memory_stress(args.memory_mb, args.duration)


if __name__ == "__main__":
    main()
