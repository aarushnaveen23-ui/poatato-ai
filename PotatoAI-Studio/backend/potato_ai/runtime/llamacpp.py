"""Windows-friendly llama.cpp server process and OpenAI-compatible streaming client."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from potato_ai import config
from .base import GenerationError, GenParams, LoadError, StreamDelta

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _JobGuard:
    """Small PID marker used by the standalone evaluation scripts."""
    def __init__(self) -> None:
        self.pid: int | None = None

    def assign(self, pid: int | None) -> None:
        self.pid = int(pid) if pid else None
        try:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            marker = config.RUNTIME_DIR / ".evaluation-job.pid"
            if self.pid is None:
                marker.unlink(missing_ok=True)
            else:
                marker.write_text(str(self.pid), encoding="ascii")
        except OSError:
            # The marker is advisory; it must never break model evaluation.
            pass


_JOB = _JobGuard()


class LlamaCppProvider:
    name = "llama.cpp"

    def __init__(self, port: int | None = None) -> None:
        self.port = int(port or config.LLAMA_PORT)
        self.process: subprocess.Popen[bytes] | None = None
        self._log_handle: Any = None
        self._started_at = 0.0
        self._exe: Path | None = None

    def pid(self) -> int | None:
        return self.process.pid if self.process and self.process.poll() is None else None

    def running(self) -> bool:
        return self.pid() is not None

    async def start(
        self,
        model_file: Path,
        alias: str,
        context_length: int,
        gpu_layers: int,
        lora_file: Path | None = None,
    ) -> None:
        if self.running():
            await self.stop()
        exe = config.find_llama_server()
        if exe is None:
            raise LoadError("llama-server was not found. Run INSTALL_DEPENDENCIES.bat again.")
        if not Path(model_file).is_file():
            raise LoadError(f"Model file is missing: {model_file}")
        if lora_file is not None and not Path(lora_file).is_file():
            raise LoadError(f"Adapter file is missing: {lora_file}")

        args = [
            str(exe), "-m", str(model_file), "--alias", str(alias),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-c", str(int(context_length)), "-ngl", str(int(gpu_layers)),
            "-np", "1", "--no-webui",
        ]
        if lora_file is not None:
            args.extend(["--lora", str(lora_file)])
        try:
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            log_path = config.DATA_DIR / "llama-server.log"
            self._log_handle = log_path.open("ab")
            self.process = subprocess.Popen(
                args,
                cwd=str(exe.parent),
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=_NO_WINDOW,
                close_fds=os.name != "nt",
            )
            self._exe = Path(exe)
            self._started_at = time.perf_counter()
        except OSError as exc:
            self._close_log()
            raise LoadError(f"Could not start llama-server: {exc}") from exc

        deadline = time.monotonic() + 360
        last_error = "server did not become ready"
        async with httpx.AsyncClient(timeout=3.0) as client:
            while time.monotonic() < deadline:
                if self.process is None or self.process.poll() is not None:
                    code = self.process.returncode if self.process else "unknown"
                    await self.stop()
                    raise LoadError(
                        f"llama-server exited during model load (exit code {code}). "
                        f"Check {config.DATA_DIR / 'llama-server.log'}"
                    )
                try:
                    response = await client.get(f"http://127.0.0.1:{self.port}/health")
                    if response.status_code == 200:
                        return
                    last_error = f"health endpoint returned HTTP {response.status_code}"
                except httpx.HTTPError as exc:
                    last_error = str(exc)
                await __import__("asyncio").sleep(0.5)
        await self.stop()
        raise LoadError(
            f"Timed out waiting for llama-server: {last_error}. "
            f"Check {config.DATA_DIR / 'llama-server.log'}"
        )

    def _close_log(self) -> None:
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None

    async def stop(self) -> None:
        proc = self.process
        self.process = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                await __import__("asyncio").to_thread(proc.wait, 10)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    await __import__("asyncio").to_thread(proc.wait, 5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        self._close_log()

    async def stream(
        self, messages: list[dict[str, Any]], params: GenParams
    ) -> AsyncIterator[StreamDelta]:
        if not self.running():
            raise GenerationError("The local llama.cpp server is not running. Load the selected model again.")

        body: dict[str, Any] = {
            "model": "local",
            "messages": messages,
            "stream": True,
            "max_tokens": max(1, int(params.max_tokens)),
            "temperature": float(params.temperature),
            "top_p": float(params.top_p),
            "top_k": int(params.top_k),
            "presence_penalty": float(params.presence_penalty),
            "chat_template_kwargs": {"enable_thinking": bool(params.thinking)},
            "stream_options": {"include_usage": True},
        }
        if params.tools:
            body["tools"] = params.tools
            body["tool_choice"] = "auto"

        url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        tool_parts: dict[int, dict[str, str]] = {}
        finish_reason = "stop"
        timings: dict[str, Any] = {}
        timeout = httpx.Timeout(600.0, connect=15.0, read=600.0, write=30.0, pool=15.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", url, json=body) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode("utf-8", "replace")[:2000]
                        raise GenerationError(f"llama.cpp returned HTTP {response.status_code}: {detail}")
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            event = __import__("json").loads(payload)
                        except ValueError:
                            continue
                        usage = event.get("usage") or {}
                        if usage:
                            timings["prompt_n"] = int(usage.get("prompt_tokens") or 0)
                            timings["predicted_n"] = int(usage.get("completion_tokens") or 0)
                        raw_timings = event.get("timings") or {}
                        if raw_timings:
                            timings["prompt_n"] = int(raw_timings.get("prompt_n") or timings.get("prompt_n", 0))
                            timings["cache_n"] = int(raw_timings.get("cache_n") or 0)
                            timings["predicted_n"] = int(raw_timings.get("predicted_n") or timings.get("predicted_n", 0))
                            timings["predicted_ms"] = float(raw_timings.get("predicted_ms") or 0.0)
                        for choice in event.get("choices") or []:
                            delta = choice.get("delta") or {}
                            content = delta.get("content")
                            if isinstance(content, str) and content:
                                yield StreamDelta(kind="content", text=content)
                            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                            if isinstance(reasoning, str) and reasoning:
                                yield StreamDelta(kind="reasoning", text=reasoning)
                            for tc in delta.get("tool_calls") or []:
                                index = int(tc.get("index", 0))
                                part = tool_parts.setdefault(index, {"id": "", "name": "", "arguments": ""})
                                if tc.get("id"):
                                    part["id"] = str(tc["id"])
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    part["name"] += str(fn["name"])
                                if fn.get("arguments"):
                                    part["arguments"] += str(fn["arguments"])
                            if choice.get("finish_reason"):
                                finish_reason = str(choice["finish_reason"])
        except GenerationError:
            raise
        except httpx.HTTPError as exc:
            raise GenerationError(f"Could not contact the local llama.cpp server: {exc}") from exc
        except (OSError, ValueError) as exc:
            raise GenerationError(f"Invalid response from llama.cpp: {exc}") from exc

        if timings.get("predicted_n") and not timings.get("predicted_ms"):
            rate = timings.get("predicted_per_second")
            if rate:
                timings["predicted_ms"] = float(timings["predicted_n"]) / float(rate) * 1000.0
        if tool_parts:
            calls = []
            for index in sorted(tool_parts):
                part = tool_parts[index]
                calls.append({"id": part["id"], "name": part["name"], "arguments": part["arguments"] or "{}"})
            yield StreamDelta(kind="tool_calls", tool_calls=calls)
        yield StreamDelta(kind="final", finish_reason=finish_reason, timings=timings)
