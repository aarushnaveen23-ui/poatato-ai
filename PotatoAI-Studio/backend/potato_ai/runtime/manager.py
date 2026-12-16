"""Model catalog, lifecycle, downloads and generation orchestration."""
from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
import psutil

from potato_ai import config, db, hardware
from .base import GenParams, LoadError, StreamDelta
from .llamacpp import LlamaCppProvider


@dataclass(slots=True)
class Loaded:
    entry: dict[str, Any]
    context_length: int
    gpu_layers: int
    load_seconds: float
    warnings: list[str] = field(default_factory=list)
    model_vram_mb: int | None = None


@dataclass(slots=True)
class MemoryPeak:
    vram_mb: int | None = None
    ram_mb: int = 0


class ModelManager:
    def __init__(self, provider: Any | None = None) -> None:
        self.provider = provider or LlamaCppProvider()
        self.gen_lock = asyncio.Lock()
        self.loaded: Loaded | None = None
        self.loading = False
        self.fallback = False
        self.last_load_failure = ""
        self._last_used = time.monotonic()
        self._background_task: asyncio.Task[None] | None = None
        self._downloads: dict[str, dict[str, Any]] = {}
        self._download_cancel: dict[str, threading.Event] = {}
        self._download_threads: dict[str, threading.Thread] = {}

    def entry(self, model_id: str) -> dict[str, Any] | None:
        return next((dict(x) for x in config.load_catalog() if x.get("id") == model_id), None)

    def resolve(self, settings: dict[str, Any], override: str = "") -> tuple[dict[str, Any], int, int, str]:
        profile = str(settings.get("profile") or "balanced")
        if profile == "auto":
            profile = hardware.recommend_profile()
        if profile not in config.PROFILES:
            profile = "balanced"
        selected_id = override or settings.get("model_id") or config.PROFILES[profile]["model_id"]
        entry = self.entry(str(selected_id))
        if entry is None:
            raise LoadError(f"Model '{selected_id}' is not in config/models.json.")
        native = int(entry.get("native_context") or 8192)
        context = int(settings.get("context_length") or config.PROFILES[profile]["context_length"])
        context = max(512, min(context, native))
        gpu_layers = int(settings.get("gpu_layers", -1))
        if gpu_layers < 0:
            gpu_layers = 99 if hardware.gpus() else 0
        return entry, context, max(0, gpu_layers), profile

    def catalog(self) -> list[dict[str, Any]]:
        hw = hardware.snapshot()
        rows = []
        for source in config.load_catalog():
            item = dict(source)
            item["installed"] = config.model_installed(item)
            item["loaded"] = bool(self.loaded and self.loaded.entry.get("id") == item.get("id"))
            item["compatibility"] = hardware.compatibility(item, hw)
            if item.get("download_available") is None:
                item["download_available"] = bool(item.get("download_url"))
            state = self._downloads.get(str(item.get("id")))
            if state:
                item["download"] = {k: v for k, v in state.items() if k != "thread"}
            rows.append(item)
        return rows

    def _missing_files(self, entry: dict[str, Any]) -> list[tuple[str, Path, int]]:
        files: list[tuple[str, Path, int]] = []
        base_path = config.model_path(entry)
        expected = int(entry.get("size_bytes") or 0)
        base_ok = base_path.exists() and (expected == 0 or base_path.stat().st_size >= expected * 0.995)
        if not base_ok:
            url = entry.get("download_url")
            if not url:
                raise LoadError(f"Model weights are not included and no download URL is configured for {entry['name']}.")
            files.append((str(url), base_path, expected))

        adapter_path = config.lora_path(entry)
        if adapter_path is not None:
            adapter_expected = int(entry.get("lora_size_bytes") or 0)
            adapter_ok = adapter_path.exists() and (adapter_expected == 0 or adapter_path.stat().st_size >= adapter_expected * 0.995)
            if not adapter_ok:
                adapter_url = entry.get("lora_url")
                if not adapter_url:
                    raise LoadError(
                        f"Adapter weights are not included for {entry['name']}; "
                        "the adapter file must be recovered or rebuilt before it can be downloaded."
                    )
                files.append((str(adapter_url), adapter_path, adapter_expected))
        return files

    def start_download(self, model_id: str) -> dict[str, Any]:
        entry = self.entry(model_id)
        if entry is None:
            raise LoadError(f"Unknown model: {model_id}")
        missing = self._missing_files(entry)
        if not missing:
            return {"ok": True, "state": "done", "model_id": model_id}
        current = self._downloads.get(model_id)
        if current and current.get("state") == "downloading":
            return {"ok": True, "state": "downloading", "model_id": model_id}
        cancel = threading.Event()
        self._download_cancel[model_id] = cancel
        self._downloads[model_id] = {
            "state": "downloading", "received": 0,
            "total": sum(x[2] for x in missing), "speed_bps": 0, "error": ""
        }
        thread = threading.Thread(target=self._download_worker, args=(model_id, missing, cancel), daemon=True)
        self._download_threads[model_id] = thread
        thread.start()
        return {"ok": True, "state": "downloading", "model_id": model_id}

    def _download_worker(self, model_id: str, missing: list[tuple[str, Path, int]], cancel: threading.Event) -> None:
        total_received = 0
        total_size = sum(x[2] for x in missing)
        started = time.monotonic()
        try:
            for url, destination, expected in missing:
                if cancel.is_set():
                    raise InterruptedError("Download paused by user.")
                destination.parent.mkdir(parents=True, exist_ok=True)
                part = destination.with_suffix(destination.suffix + ".part")
                received = 0
                with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as response:
                    response.raise_for_status()
                    content_length = int(response.headers.get("content-length") or 0)
                    if expected and content_length and content_length < expected * 0.995:
                        raise RuntimeError(f"Download is smaller than expected for {destination.name}.")
                    with part.open("wb") as handle:
                        for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                            if cancel.is_set():
                                raise InterruptedError("Download paused by user.")
                            if chunk:
                                handle.write(chunk)
                                received += len(chunk)
                                elapsed = max(0.01, time.monotonic() - started)
                                total_received += len(chunk)
                                self._downloads[model_id].update({
                                    "received": total_received,
                                    "total": total_size or total_received,
                                    "speed_bps": int(total_received / elapsed),
                                })
                if expected and received < expected * 0.995:
                    raise RuntimeError(f"Downloaded {destination.name} is incomplete ({received} of {expected} bytes).")
                part.replace(destination)
            self._downloads[model_id].update({
                "state": "done", "received": total_received,
                "total": total_size or total_received, "speed_bps": 0, "error": ""
            })
        except InterruptedError as exc:
            self._downloads[model_id].update({
                "state": "paused", "received": total_received, "error": str(exc), "speed_bps": 0
            })
            for _url, destination, _size in missing:
                destination.with_suffix(destination.suffix + ".part").unlink(missing_ok=True)
        except Exception as exc:
            self._downloads[model_id].update({
                "state": "error", "received": total_received,
                "error": f"{type(exc).__name__}: {exc}", "speed_bps": 0
            })
        finally:
            self._download_threads.pop(model_id, None)

    def cancel_download(self, model_id: str) -> None:
        event = self._download_cancel.get(model_id)
        if event:
            event.set()

    def delete_model(self, model_id: str) -> None:
        entry = self.entry(model_id)
        if entry is None:
            raise LoadError(f"Unknown model: {model_id}")
        if self.loaded and self.loaded.entry.get("id") == model_id:
            raise LoadError("Unload this model before deleting it.")
        # An adapter entry shares its base GGUF by design.
        shared = bool(entry.get("lora_file")) or any(
            x.get("id") != model_id and x.get("file") == entry.get("file")
            for x in config.load_catalog()
        )
        if not shared:
            config.model_path(entry).unlink(missing_ok=True)
        adapter = config.lora_path(entry)
        if adapter is not None:
            adapter.unlink(missing_ok=True)

    async def ensure_loaded(self, settings: dict[str, Any], model_id: str = "", force: bool = False) -> tuple[Loaded, bool]:
        entry, context, layers, _profile = self.resolve(settings, model_id)
        # The real llama.cpp provider requires model weights on disk. Fake
        # providers used by unit tests intentionally simulate loads without them.
        if isinstance(self.provider, LlamaCppProvider) and not config.model_installed(entry):
            self._missing_files(entry)
            raise LoadError(f"Download {entry['name']} in Settings > Models before loading it.")
        if self.loaded and self.loaded.entry.get("id") == entry.get("id") and not force and self.provider.running():
            self._last_used = time.monotonic()
            return self.loaded, False

        self.loading = True
        self.last_load_failure = ""
        self.fallback = False
        start = time.perf_counter()
        before_vram = hardware.vram_used_mb()
        warnings: list[str] = []
        try:
            await self.unload()
            attempts: list[tuple[int, int]] = [(context, layers)]
            lower = context
            while lower > 2048:
                lower = max(2048, lower // 2)
                if (lower, layers) not in attempts:
                    attempts.append((lower, layers))
            if layers != 0:
                attempts.append((max(2048, lower), 0))
            last: Exception | None = None
            for attempt_context, attempt_layers in attempts:
                try:
                    model_path = config.model_path(entry)
                    adapter_path = config.lora_path(entry)
                    if isinstance(self.provider, LlamaCppProvider):
                        await self.provider.start(
                            model_path, entry["id"], attempt_context, attempt_layers, lora_file=adapter_path
                        )
                    else:
                        await self.provider.start(model_path, entry["id"], attempt_context, attempt_layers)
                    elapsed = time.perf_counter() - start
                    if attempt_context != context or attempt_layers != layers:
                        self.fallback = True
                        warnings.append(
                            f"Requested settings did not fit; loaded with {attempt_context:,} context "
                            f"and {attempt_layers} GPU layers."
                        )
                    after_vram = hardware.vram_used_mb()
                    delta = max(0, after_vram - before_vram) if after_vram is not None and before_vram is not None else None
                    self.loaded = Loaded(
                        entry=dict(entry), context_length=attempt_context, gpu_layers=attempt_layers,
                        load_seconds=round(elapsed, 2), warnings=warnings, model_vram_mb=delta
                    )
                    self._last_used = time.monotonic()
                    return self.loaded, True
                except LoadError as exc:
                    last = exc
                    self.last_load_failure = str(exc)
                    try:
                        await self.provider.stop()
                    except Exception:
                        pass
            raise LoadError(f"The model could not be loaded with the available memory. Last error: {last}")
        finally:
            self.loading = False

    async def unload(self) -> None:
        await self.provider.stop()
        self.loaded = None
        self.fallback = False

    def status(self) -> dict[str, Any]:
        loaded = self.loaded
        return {
            "loaded": bool(loaded and self.provider.running()),
            "loading": self.loading,
            "model_id": loaded.entry.get("id") if loaded else "",
            "model_name": loaded.entry.get("name") if loaded else "",
            "quantization": loaded.entry.get("quantization", "") if loaded else "",
            "provider": getattr(self.provider, "name", "local runtime"),
            "context_length": loaded.context_length if loaded else 0,
            "gpu_layers": loaded.gpu_layers if loaded else 0,
            "load_seconds": loaded.load_seconds if loaded else 0,
            "model_vram_mb": loaded.model_vram_mb if loaded else None,
            "warnings": list(loaded.warnings) if loaded else [],
            "fallback": self.fallback,
            "last_load_failure": self.last_load_failure,
        }

    async def stream(self, messages: list[dict[str, Any]], params: GenParams) -> AsyncIterator[StreamDelta]:
        self._last_used = time.monotonic()
        if not self.provider.running():
            raise LoadError("No model is loaded. Choose and load a model in Settings > Models.")
        async for delta in self.provider.stream(messages, params):
            self._last_used = time.monotonic()
            yield delta

    @contextlib.asynccontextmanager
    async def measure_memory(self):
        peak = MemoryPeak()

        def sample() -> None:
            vm = psutil.virtual_memory()
            used_ram = int((vm.total - vm.available) / 2**20)
            peak.ram_mb = max(peak.ram_mb, used_ram)
            used_vram = hardware.vram_used_mb()
            if used_vram is not None:
                peak.vram_mb = max(peak.vram_mb or 0, used_vram)

        sample()
        stop = asyncio.Event()

        async def watch() -> None:
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    sample()

        task = asyncio.create_task(watch())
        try:
            yield peak
        finally:
            stop.set()
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            sample()

    def start_background(self) -> None:
        if self._background_task is None or self._background_task.done():
            self._background_task = asyncio.create_task(self._idle_unload_loop())

    async def _idle_unload_loop(self) -> None:
        while True:
            await asyncio.sleep(15)
            if self.loaded is None or self.gen_lock.locked():
                continue
            try:
                minutes = int(db.get_settings().get("idle_unload_minutes", 15))
            except Exception:
                minutes = 15
            if minutes > 0 and time.monotonic() - self._last_used >= minutes * 60:
                await self.unload()

    async def shutdown(self) -> None:
        if self._background_task:
            self._background_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._background_task
            self._background_task = None
        for event in self._download_cancel.values():
            event.set()
        await self.unload()


manager = ModelManager()
