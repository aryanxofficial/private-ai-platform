# ADR 0014: English-only MVP

- **Status:** Accepted (2026-12-18)
- **Decision ID:** D14

## Context
Multilingual support changes the embedding model choice and doubles the evaluation effort.

## Decision
The MVP corpus, prompts and eval set are English only.

## Consequences
nomic-embed-text is the default embedding model. bge-m3 is the candidate when Hindi/Hinglish is added.
