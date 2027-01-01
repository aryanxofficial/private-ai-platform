# ADR 0002: Ollama runs natively on the macOS host

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D2

## Context
Docker on macOS has no access to the Apple GPU (Metal). LLM inference in a container would be CPU-only and many times slower.

## Decision
Ollama runs natively on the Mac, bound to 127.0.0.1. Every other component runs in Docker Compose. Containers reach Ollama only through the gateway's allowlisted route.

## Consequences
Fast local inference. The LLM runtime sits outside Docker's network controls, so its isolation is demonstrated separately (loopback binding, model allowlist, macOS firewall, offline demo). The `LLMProvider` interface keeps vLLM or llama.cpp containers possible for Linux/Kubernetes.
