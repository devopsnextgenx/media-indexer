"""Multi-provider LLM client abstraction.

Supports Ollama and llama.cpp (OpenAI-compatible) providers, each with their
own set of hosts and model name. The `LLMProviderPool` tracks health of every
host across every provider and assigns each parse request to one healthy
endpoint using global round-robin scheduling. Separate files can be processed
concurrently without sending the same request to every endpoint.

Each provider dispatches using its own configured model name. Requests are
assigned round-robin across healthy endpoints, while concurrent workers
process separate files in parallel.

Classes
-------
_EndpointState      – internal state for a single host URL
_ProviderStats      – per-provider request counters and timing
_OllamaServerPool   – health pool for one provider type (ollama / llama.cpp)
LLMProviderPool     – top-level pool that owns one _OllamaServerPool per
                      configured provider name (e.g. "ollama", "llama.cpp")
BaseLLMClient       – abstract interface: generate(), chat()
OllamaLLMClient     – Ollama implementation (/api/generate, /api/chat)
LlamaCppLLMClient   – llama.cpp OpenAI-compatible implementation
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import requests

from media_indexer.config import settings
from media_indexer.database import mysql_db_instance

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal health state for a single host URL
# ---------------------------------------------------------------------------
@dataclass
class _EndpointState:
    endpoint: str
    healthy: bool = True
    last_checked: float = 0.0
    next_retry_at: float = 0.0
    last_error: Optional[str] = None


# ---------------------------------------------------------------------------
# Per-provider statistics tracking
# ---------------------------------------------------------------------------
@dataclass
class _ProviderStats:
    """Thread-safe counters for one provider."""
    successful_requests: int = 0
    failed_requests: int = 0
    total_processing_time: float = 0.0
    _active_requests: dict[object, str] = field(default_factory=dict)
    _batch_successful: int = 0
    _batch_failed: int = 0
    _batch_processing_time: float = 0.0
    _requests_since_flush: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def record_start(self, request_id: object, file_name: str) -> None:
        with self._lock:
            self._active_requests[request_id] = file_name

    def record_result(self, request_id: object, succeeded: bool, elapsed: float) -> dict | None:
        with self._lock:
            self._active_requests.pop(request_id, None)
            if succeeded:
                self.successful_requests += 1
                self._batch_successful += 1
            else:
                self.failed_requests += 1
                self._batch_failed += 1
            self.total_processing_time += elapsed
            self._batch_processing_time += elapsed
            self._requests_since_flush += 1

            if self._requests_since_flush < 25:
                return None

            batch = {
                "successful_requests": self._batch_successful,
                "failed_requests": self._batch_failed,
                "total_processing_time": self._batch_processing_time,
            }
            self._batch_successful = 0
            self._batch_failed = 0
            self._batch_processing_time = 0.0
            self._requests_since_flush = 0
            return batch

    def restore_batch(self, batch: dict) -> None:
        with self._lock:
            self._batch_successful += batch["successful_requests"]
            self._batch_failed += batch["failed_requests"]
            self._batch_processing_time += batch["total_processing_time"]

    @property
    def avg_time(self) -> float:
        with self._lock:
            count = self.successful_requests + self.failed_requests
            if count == 0:
                return 0.0
            return self.total_processing_time / count

    @property
    def current_file_safe(self) -> str:
        with self._lock:
            return next(iter(self._active_requests.values()), "")

    def snapshot(self) -> dict:
        """Return a snapshot of all counters (thread-safe)."""
        with self._lock:
            count = self.successful_requests + self.failed_requests
            avg = self.total_processing_time / count if count > 0 else 0.0
            return {
                "successful_requests": self.successful_requests,
                "failed_requests": self.failed_requests,
                "total_requests": count,
                "requests_in_progress": len(self._active_requests),
                "total_processing_time": round(self.total_processing_time, 2),
                "avg_time_per_request": round(avg, 3),
                "current_file": next(iter(self._active_requests.values()), ""),
            }


# ---------------------------------------------------------------------------
# Health pool for one provider type (manages multiple hosts)
# ---------------------------------------------------------------------------
class _OllamaServerPool:
    """Tracks a set of base URLs for *one* provider type and hands out
    healthy ones via round-robin.

    Health is determined by a lightweight probe (provider-specific). A server
    that fails is marked unhealthy and skipped until its backoff window elapses.
    """

    def __init__(
        self,
        provider_name: str,
        endpoints: list[str],
        model_name: str,
        unhealthy_backoff_seconds: int = 30,
        retry_wait_seconds: int = 15,
        enabled: bool = True,
        probe_timeout: float = 3.0,
        probe_fn: Optional[Callable[[str], bool]] = None,
    ):
        endpoints = [e.rstrip("/") for e in endpoints if e]
        if not endpoints:
            raise ValueError(f"{provider_name} pool requires at least one endpoint")
        self._lock = threading.Lock()
        self.provider_name = provider_name
        self.model_name = model_name
        self.enabled = enabled
        self._states: dict[str, _EndpointState] = {e: _EndpointState(e) for e in endpoints}
        self._order = list(self._states.keys())
        self._rr_index = 0
        self.unhealthy_backoff_seconds = unhealthy_backoff_seconds
        self.retry_wait_seconds = retry_wait_seconds
        self.probe_timeout = probe_timeout
        self.probe_fn = probe_fn or self._default_probe
        # Per-provider stats tracking
        self._stats = _ProviderStats()

    # -- health probing ------------------------------------------------
    @staticmethod
    def _default_probe(endpoint: str) -> bool:
        """Ollama-style probe: GET /api/tags."""
        try:
            res = requests.get(f"{endpoint}/api/tags", timeout=3.0)
            return res.status_code == 200
        except Exception:
            return False

    def mark_unhealthy(self, endpoint: str, error: str = ""):
        with self._lock:
            st = self._states.get(endpoint)
            if not st:
                return
            st.healthy = False
            st.last_error = error
            st.last_checked = time.time()
            st.next_retry_at = st.last_checked + self.unhealthy_backoff_seconds

    def mark_healthy(self, endpoint: str):
        with self._lock:
            st = self._states.get(endpoint)
            if not st:
                return
            st.healthy = True
            st.last_error = None
            st.last_checked = time.time()
            st.next_retry_at = 0.0

    # -- selection --------------------------------------------------------
    def get_available_endpoint(self) -> Optional[str]:
        """Returns a healthy endpoint (round-robin), re-probing if backoff
        elapsed. Returns None if nothing is reachable."""
        if not self.enabled:
            return None

        now = time.time()
        with self._lock:
            order = self._order[self._rr_index:] + self._order[: self._rr_index]

        for ep in order:
            st = self._states[ep]
            if not st.healthy and now < st.next_retry_at:
                continue
            if not st.healthy and now >= st.next_retry_at:
                if self.probe_fn(ep):
                    self.mark_healthy(ep)
                else:
                    with self._lock:
                        st.next_retry_at = now + self.unhealthy_backoff_seconds
                    continue
            with self._lock:
                self._rr_index = (self._order.index(ep) + 1) % len(self._order)
            return ep
        return None

    def get_all_healthy_endpoints(self) -> list[str]:
        """Return enabled endpoints that are healthy or pass a retry probe."""
        if not self.enabled:
            return []

        now = time.time()
        with self._lock:
            states = [
                (ep, st.healthy, st.next_retry_at)
                for ep, st in self._states.items()
            ]

        result = []
        for ep, healthy, next_retry_at in states:
            if healthy:
                result.append(ep)
                continue
            if now < next_retry_at:
                continue

            probe_succeeded = self.probe_fn(ep)
            with self._lock:
                st = self._states[ep]
                if st.healthy:
                    result.append(ep)
                elif st.next_retry_at == next_retry_at:
                    st.last_checked = now
                    if probe_succeeded:
                        st.healthy = True
                        st.last_error = None
                        st.next_retry_at = 0.0
                        result.append(ep)
                    else:
                        st.next_retry_at = now + self.unhealthy_backoff_seconds
        return result

    # -- stats recording --------------------------------------------------
    def record_request_start(self, request_id: object, file_name: str) -> None:
        self._stats.record_start(request_id, file_name)

    def record_request_result(self, request_id: object, succeeded: bool, elapsed: float) -> None:
        batch = self._stats.record_result(request_id, succeeded, elapsed)
        if batch:
            self._flush_stats_to_db(batch)

    def _flush_stats_to_db(self, batch: dict) -> None:
        """Persist one 25-request batch without resetting live process counters."""
        if not mysql_db_instance.enabled:
            return
        request_count = batch["successful_requests"] + batch["failed_requests"]
        try:
            persisted = mysql_db_instance.upsert_provider_stats(
                provider_name=self.provider_name,
                total_successful=batch["successful_requests"],
                total_failed=batch["failed_requests"],
                avg_time_per_request=batch["total_processing_time"] / request_count,
                total_processing_time=batch["total_processing_time"],
            )
        except Exception:
            self._stats.restore_batch(batch)
            logger.exception("Failed to persist provider stats for '%s'", self.provider_name)
            return
        if not persisted:
            self._stats.restore_batch(batch)
            logger.warning("Provider stats batch was not persisted for '%s'", self.provider_name)

    def get_stats(self) -> dict:
        """Return current stats snapshot for this provider."""
        return self._stats.snapshot()

    # -- status -----------------------------------------------------------
    def status(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "provider": self.provider_name,
                    "endpoint": e,
                    "model": self.model_name,
                    "enabled": self.enabled,
                    "healthy": st.healthy,
                    "last_checked": st.last_checked,
                    "next_retry_at": st.next_retry_at,
                    "last_error": st.last_error,
                }
                for e, st in self._states.items()
            ]

    def refresh_all(self) -> list[dict]:
        """Re-probe every endpoint."""
        for ep in self._order:
            if self.probe_fn(ep):
                self.mark_healthy(ep)
            else:
                self.mark_unhealthy(ep, "probe failed")
        return self.status()


# ---------------------------------------------------------------------------
# Abstract LLM client interface
# ---------------------------------------------------------------------------
class BaseLLMClient(ABC):
    """Minimal interface that every LLM provider client must implement."""

    @abstractmethod
    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        ...

    @abstractmethod
    def chat(self, messages: list[dict], format: dict | str | None = None,
             options: dict | None = None, timeout: float = 60.0) -> str:
        ...


# ---------------------------------------------------------------------------
# Ollama client
# ---------------------------------------------------------------------------
class _OllamaRealLLMClient(BaseLLMClient):
    """Ollama text-generation/chat client.

    When a `base_url` is supplied, this client is pinned to the endpoint
    selected by the multi-provider scheduler.
    Otherwise it falls back to the pool's round-robin selection.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model_name: str | None = None,
        pool: Optional[_OllamaServerPool] = None,
        api_key: str = "",
    ):
        # Explicit base_url pins this request to its scheduled endpoint.
        if base_url:
            ep = base_url
        elif pool is not None:
            ep = pool.get_available_endpoint() or ""
        else:
            ep = ""
            if hasattr(settings.llm, "providers") and "ollama" in settings.llm.providers:
                ep = settings.llm.providers["ollama"].host
        self.base_url = ep.rstrip("/") if ep else ""
        self.model_name = model_name or "gemma4:e2b"
        self.pool = pool

    def _resolve_base(self) -> str:
        """Explicit base_url wins; otherwise ask the pool."""
        if self.base_url:
            return self.base_url
        if self.pool:
            return self.pool.get_available_endpoint() or ""
        return ""

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        url_base = self._resolve_base()
        url = f"{url_base}/api/generate"
        payload = {"model": self.model_name, "prompt": prompt, "stream": False}
        if system_prompt:
            payload["system"] = system_prompt
        try:
            res = requests.post(url, json=payload, timeout=60)
            res.raise_for_status()
            if self.pool and url_base:
                self.pool.mark_healthy(url_base)
            return res.json().get("response", "")
        except Exception as e:
            logger.error(f"Ollama generate failed on {url}: {e}")
            if self.pool and url_base:
                self.pool.mark_unhealthy(url_base, str(e))
            raise

    def chat(self, messages: list[dict], format: dict | str | None = None,
             options: dict | None = None, timeout: float = 60.0) -> str:
        url_base = self._resolve_base()
        url = f"{url_base}/api/chat"
        payload = {"model": self.model_name, "messages": messages, "stream": False}
        if format is not None:
            payload["format"] = format
        if options:
            payload["options"] = options
        try:
            res = requests.post(url, json=payload, timeout=timeout)
            res.raise_for_status()
            if self.pool and url_base:
                self.pool.mark_healthy(url_base)
            return res.json().get("message", {}).get("content", "")
        except Exception as e:
            logger.error(f"Ollama chat failed on {url}: {e}")
            if self.pool and url_base:
                self.pool.mark_unhealthy(url_base, str(e))
            raise

    def is_any_endpoint_available(self) -> bool:
        if self.pool:
            return self.pool.get_available_endpoint() is not None
        try:
            requests.get(f"{self.base_url}/api/tags", timeout=3)
            return True
        except Exception:
            return False


# Public alias (will be re-bound at the bottom to the legacy wrapper)
OllamaLLMClient = _OllamaRealLLMClient


# ---------------------------------------------------------------------------
# llama.cpp (OpenAI-compatible) client
# ---------------------------------------------------------------------------
class LlamaCppLLMClient(BaseLLMClient):
    """OpenAI-compatible client for llama.cpp and Strata endpoints.

    Same pinning semantics as _OllamaRealLLMClient: an explicit `base_url`
    pins the client to that endpoint; otherwise the pool round-robins.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model_name: str | None = None,
        pool: Optional[_OllamaServerPool] = None,
        api_key: str = "",
    ):
        if base_url:
            ep = base_url
        elif pool is not None:
            ep = pool.get_available_endpoint() or ""
        else:
            ep = ""
            for prov in settings.llm.providers.values():
                ep = prov.host
                break
        self.base_url = ep.rstrip("/") if ep else ""
        self.model_name = model_name or "qwen4-35b-a3b-ud-iq4_xs"
        self.pool = pool
        self.api_key = api_key

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _resolve_base(self) -> str:
        if self.base_url:
            return self.base_url
        if self.pool:
            return self.pool.get_available_endpoint() or ""
        return ""

    @staticmethod
    def _api_base(endpoint: str) -> str:
        endpoint = endpoint.rstrip("/")
        return endpoint if endpoint.endswith("/v1") else f"{endpoint}/v1"

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        url_base = self._resolve_base()
        url = f"{self._api_base(url_base)}/chat/completions"
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": self.model_name, "messages": messages, "stream": False}
        try:
            res = requests.post(url, json=payload, headers=self._headers(), timeout=60)
            res.raise_for_status()
            if self.pool and url_base:
                self.pool.mark_healthy(url_base)
            return res.json()["choices"][0]["message"]["content"]
        except Exception as e:
            logger.error(f"llama.cpp generate failed on {url}: {e}")
            if self.pool and url_base:
                self.pool.mark_unhealthy(url_base, str(e))
            raise

    def chat(self, messages: list[dict], format: dict | str | None = None,
             options: dict | None = None, timeout: float = 60.0) -> str:
        url_base = self._resolve_base()
        url = f"{self._api_base(url_base)}/chat/completions"
        payload = {"model": self.model_name, "messages": messages, "stream": False}
        if format is not None:
            # llama.cpp supports response_format for JSON schema
            if isinstance(format, dict):
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "output", "schema": format},
                }
            else:
                payload["response_format"] = {"type": "json"}
        if options:
            if "temperature" in options:
                payload["temperature"] = options["temperature"]
        try:
            res = requests.post(url, json=payload, headers=self._headers(), timeout=timeout)
            res.raise_for_status()
            if self.pool and url_base:
                self.pool.mark_healthy(url_base)
            return res.json()["choices"][0]["message"]["content"]
        except Exception as e:
            logger.error(f"llama.cpp chat failed on {url}: {e}")
            if self.pool and url_base:
                self.pool.mark_unhealthy(url_base, str(e))
            raise

    @staticmethod
    def _probe(endpoint: str, api_key: str = "") -> bool:
        """Probe an OpenAI-compatible endpoint using GET /v1/models."""
        try:
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            res = requests.get(
                f"{LlamaCppLLMClient._api_base(endpoint)}/models",
                headers=headers,
                timeout=3.0,
            )
            return res.status_code == 200
        except Exception:
            return False


def _uses_openai_compatible_api(provider_name: str) -> bool:
    normalized_name = provider_name.lower()
    return (
        normalized_name.startswith(("llama", "openai"))
        or normalized_name in {"llcpp", "strata"}
    )


# ---------------------------------------------------------------------------
# Shared embedding pool (ollama only, backward-compatible)
# ---------------------------------------------------------------------------
def _build_pool(
    cfg,
    backoff_attr="unhealthy_backoff_seconds",
    wait_attr="retry_wait_seconds",
    provider_name="embedding",
    probe_fn=None,
) -> Optional[_OllamaServerPool]:
    endpoints = cfg.all_endpoints() if hasattr(cfg, "all_endpoints") else [cfg.host]
    if not endpoints:
        return None
    model = getattr(cfg, "model_name", "")
    return _OllamaServerPool(
        provider_name=provider_name,
        endpoints=endpoints,
        model_name=model,
        unhealthy_backoff_seconds=getattr(cfg, backoff_attr, 30),
        retry_wait_seconds=getattr(cfg, wait_attr, 15),
        probe_fn=probe_fn,
    )


# ---------------------------------------------------------------------------
# Top-level multi-provider pool
# ---------------------------------------------------------------------------
class LLMProviderPool:
    """Manages health and dispatch across multiple LLM providers (ollama,
    llama.cpp, ...). Each provider has its own set of hosts and model name.

    Each chat request is sent to one healthy endpoint, selected round-robin
    across all providers and endpoints. Each endpoint uses its provider's
    configured model. Failed endpoints are marked unhealthy automatically."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pools: dict[str, _OllamaServerPool] = {}
        self._dispatch_index = 0
        self._build_pools()

    def _build_pools(self):
        """Create a pool for each provider defined in config.llm.providers."""
        llm_cfg = settings.llm
        if not hasattr(llm_cfg, "providers") or not llm_cfg.providers:
            # Legacy single-provider config fallback
            host = getattr(llm_cfg, "host", "")
            model = getattr(llm_cfg, "model_name", "")
            if host:
                self._pools["ollama"] = _OllamaServerPool(
                    provider_name="ollama",
                    endpoints=[host] + [e for e in getattr(llm_cfg, "endpoints", []) if e != host],
                    model_name=model,
                    unhealthy_backoff_seconds=getattr(llm_cfg, "unhealthy_backoff_seconds", 30),
                    retry_wait_seconds=getattr(llm_cfg, "retry_wait_seconds", 15),
                )
            return

        for name, prov in llm_cfg.providers.items():
            probe_fn = None
            if _uses_openai_compatible_api(name):
                api_key = prov.resolved_api_key()
                probe_fn = lambda endpoint, key=api_key: LlamaCppLLMClient._probe(endpoint, key)
            self._pools[name] = _OllamaServerPool(
                provider_name=name,
                endpoints=prov.all_endpoints(),
                model_name=prov.model_name,
                unhealthy_backoff_seconds=prov.unhealthy_backoff_seconds,
                retry_wait_seconds=prov.retry_wait_seconds,
                enabled=prov.enabled,
                probe_fn=probe_fn,
            )

    def get_client(
        self,
        provider_name: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
    ) -> BaseLLMClient:
        """Return a client instance for the given provider (or auto-detect)."""
        if provider_name is None:
            # Pick the first healthy provider
            for pname in self._pools:
                if self.get_healthy_endpoints(pname):
                    provider_name = pname
                    break
            if provider_name is None:
                provider_name = list(self._pools.keys())[0]

        pool = self._pools.get(provider_name)
        if pool is None:
            raise ValueError(f"Unknown provider: {provider_name}")

        mname = model_name or pool.model_name
        if _uses_openai_compatible_api(provider_name):
            provider = settings.llm.providers.get(provider_name)
            api_key = provider.resolved_api_key() if provider else ""
            return LlamaCppLLMClient(
                base_url=base_url,
                model_name=mname,
                pool=pool,
                api_key=api_key,
            )
        return _OllamaRealLLMClient(base_url=base_url, model_name=mname, pool=pool)

    def get_healthy_endpoints(self, provider_name: str | None = None) -> list[dict]:
        """Return healthy endpoint info for all (or one) provider(s)."""
        result = []
        with self._lock:
            names = [provider_name] if provider_name else list(self._pools.keys())
            pools = [(pname, self._pools.get(pname)) for pname in names]
        for pname, pool in pools:
            if pool:
                for ep in pool.get_all_healthy_endpoints():
                    result.append({"provider": pname, "endpoint": ep, "model": pool.model_name})
        return result

    def _chat_one(
        self,
        messages: list[dict],
        format: dict | str | None = None,
        options: dict | None = None,
        timeout: float = 60.0,
        file_name: str = "",
    ) -> tuple[str, str]:
        """Send a request to one healthy endpoint, selected round-robin."""
        with self._lock:
            pools = list(self._pools.items())
        candidates: list[tuple[str, _OllamaServerPool, str]] = []
        for pname, pool in pools:
            candidates.extend(
                (pname, pool, endpoint)
                for endpoint in pool.get_all_healthy_endpoints()
            )
        if not candidates:
            raise RuntimeError("No healthy LLM endpoints available")
        with self._lock:
            candidate_index = self._dispatch_index % len(candidates)
            provider_name, provider_pool, endpoint = candidates[candidate_index]
            self._dispatch_index = (candidate_index + 1) % len(candidates)

        provider_model = provider_pool.model_name
        client = self.get_client(
            provider_name=provider_name,
            model_name=provider_model,
            base_url=endpoint,
        )
        label = f"{provider_name}/{endpoint}({provider_model})"
        request_id = object()
        started_at = time.perf_counter()
        provider_pool.record_request_start(request_id, file_name)
        logger.info("Dispatching one LLM request to %s", label)
        try:
            content = client.chat(
                messages=messages,
                format=format,
                options=options,
                timeout=timeout,
            )
        except Exception:
            provider_pool.record_request_result(
                request_id, False, time.perf_counter() - started_at
            )
            raise

        provider_pool.record_request_result(
            request_id, True, time.perf_counter() - started_at
        )
        return content, label

    def chat_parallel(
        self,
        messages: list[dict],
        format: dict | str | None = None,
        options: dict | None = None,
        timeout: float = 60.0,
        model_name: str | None = None,
        file_name: str = "",
    ) -> tuple[str, str]:
        """Compatibility alias; dispatches each request to a single endpoint."""
        return self.chat(
            messages,
            format=format,
            options=options,
            timeout=timeout,
            file_name=file_name,
        )

    def chat(
        self,
        messages: list[dict],
        format: dict | str | None = None,
        options: dict | None = None,
        timeout: float = 60.0,
        model_name: str | None = None,
        file_name: str = "",
    ) -> tuple[str, str]:
        """Dispatch one request to one healthy endpoint.

        `model_name` remains accepted for compatibility, but configured
        provider models are used so round-robin scheduling includes every
        provider.
        """
        return self._chat_one(
            messages,
            format=format,
            options=options,
            timeout=timeout,
            file_name=file_name,
        )

    def is_any_endpoint_available(self) -> bool:
        return len(self.get_healthy_endpoints()) > 0

    def get_all_provider_stats(self) -> list[dict]:
        """Return stats for every configured provider."""
        with self._lock:
            result = []
            for pname, pool in self._pools.items():
                snap = pool.get_stats()
                snap["provider"] = pname
                snap["model"] = pool.model_name
                snap["enabled"] = pool.enabled
                result.append(snap)
            return result

    def status(self) -> list[dict]:
        with self._lock:
            result = []
            for pool in self._pools.values():
                result.extend(pool.status())
            return result

    def refresh_all(self) -> list[dict]:
        with self._lock:
            result = []
            for pool in self._pools.values():
                result.extend(pool.refresh_all())
            return result


# ---------------------------------------------------------------------------
# Backward-compatible singleton pools
# ---------------------------------------------------------------------------
llm_provider_pool: LLMProviderPool = LLMProviderPool()

# Legacy single-pool references kept for backward compatibility
llm_pool: Optional[_OllamaServerPool] = None
embedding_pool: Optional[_OllamaServerPool] = None

_cfg = getattr(settings, "embedding", None)
if _cfg and hasattr(_cfg, "endpoints"):
    eps = [e for e in (_cfg.endpoints or []) if e != _cfg.host]
    if eps:
        embedding_pool = _build_pool(_cfg, provider_name="embedding")

if settings.llm.providers:
    first_provider_name = next(iter(settings.llm.providers), None)
    if first_provider_name:
        prov = settings.llm.providers[first_provider_name]
        probe_fn = None
        if _uses_openai_compatible_api(first_provider_name):
            api_key = prov.resolved_api_key()
            probe_fn = lambda endpoint, key=api_key: LlamaCppLLMClient._probe(endpoint, key)
        llm_pool = _OllamaServerPool(
            provider_name=first_provider_name,
            endpoints=prov.all_endpoints(),
            model_name=prov.model_name,
            unhealthy_backoff_seconds=prov.unhealthy_backoff_seconds,
            retry_wait_seconds=prov.retry_wait_seconds,
            probe_fn=probe_fn,
        )


class OllamaEmbeddingClient:
    def __init__(self, base_url: str | None = None, model_name: str | None = None):
        self.base_url = (base_url or settings.embedding.host).rstrip("/")
        self.model_name = model_name or settings.embedding.model_name
        self.pool = embedding_pool

    def encode(self, text: str | list[str], batch_size: int | None = None, **kwargs) -> list[float] | list[list[float]]:
        inputs = [text] if isinstance(text, str) else text
        base = (self.pool.get_available_endpoint() if self.pool else None) or self.base_url
        url = f"{base}/api/embed"
        payload = {"model": self.model_name, "input": inputs}
        try:
            res = requests.post(url, json=payload, timeout=30)
            res.raise_for_status()
            if self.pool:
                self.pool.mark_healthy(base)
            embeddings = res.json().get("embeddings", [])
            return embeddings[0] if isinstance(text, str) else embeddings
        except Exception as e:
            logger.error(f"Ollama embedding request failed on {url}: {e}")
            if self.pool:
                self.pool.mark_unhealthy(base, str(e))
            raise


class OllamaLLMClientLegacy:
    """Backward-compatible LLM client — delegates to the multi-provider pool.

    Each request goes to one endpoint selected round-robin across all healthy
    providers. Each provider uses its own configured model.
    """

    def __init__(self, base_url: str | None = None, model_name: str | None = None,
                 pool: Optional[_OllamaServerPool] = None):
        # Determine preference model name: explicit > jobs config > first provider
        if model_name:
            self.model_name = model_name
        elif hasattr(settings.jobs, 'llm_parsing') and settings.jobs.llm_parsing.model_name:
            self.model_name = settings.jobs.llm_parsing.model_name
        else:
            providers = getattr(settings.llm, "providers", {})
            if providers:
                first_prov = next(iter(providers.values()), None)
                self.model_name = first_prov.model_name if first_prov else ""
            else:
                self.model_name = ""

        # Determine provider from base_url if provided
        self.provider_name = None
        providers = getattr(settings.llm, "providers", {})
        if base_url and providers:
            for pname, prov in providers.items():
                if base_url.rstrip("/") == prov.host.rstrip("/") or base_url.rstrip("/") in prov.all_endpoints():
                    self.provider_name = pname
                    break

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        client = llm_provider_pool.get_client(
            provider_name=self.provider_name,
            model_name=self.model_name,
        )
        return client.generate(prompt, system_prompt)

    def chat(self, messages: list[dict], format: dict | str | None = None,
             options: dict | None = None, timeout: float = 60.0,
             file_name: str = "") -> tuple[str, str]:
        """Dispatches one request to one healthy provider endpoint.

        Returns (content, provider_label) where provider_label identifies the
        selected endpoint (e.g. 'ollama/http://host:11434(gemma4:e2b)').
        """
        return llm_provider_pool.chat(
            messages=messages, format=format, options=options, timeout=timeout,
            model_name=self.model_name, file_name=file_name,
        )

    def is_any_endpoint_available(self) -> bool:
        return llm_provider_pool.is_any_endpoint_available()

    def wait_until_available(
        self,
        should_stop: Optional[Callable[[], bool]] = None,
        on_waiting: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Blocks until any LLM endpoint becomes available, or
        `should_stop()` returns True. Returns False if it gave up."""
        while True:
            if self.is_any_endpoint_available():
                return True
            if should_stop and should_stop():
                return False
            if on_waiting:
                on_waiting()
            providers = getattr(settings.llm, "providers", {})
            wait_secs = 15
            if providers:
                wait_secs = next(iter(providers.values())).retry_wait_seconds
            time.sleep(wait_secs)

    def get_healthy_endpoints(self) -> list[dict]:
        """Return all currently healthy endpoints across all providers."""
        return llm_provider_pool.get_healthy_endpoints()


# Keep the old name for backward compatibility in imports
OllamaLLMClient = OllamaLLMClientLegacy
