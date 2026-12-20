# Technical-term recording script

Purpose: measure **term-level WER** on interview-style technical vocabulary. The real measurement needs a human speaker - TTS recordings are only a wiring check and must be labelled as such.

## Setup

- Quiet room, no fan/noise, mic 15-20 cm from the mouth.
- Mono WAV, 16 kHz or higher, 16-bit.
- One sentence per file, named `tt01.wav` ... `tt10.wav`.
- Put the files in `backend/eval/.cache/term_recordings/`.
- Create `recordings.json` next to them:

```json
[
  {"file": "tt01.wav", "sentence_id": "tt01", "speaker": "speaker-1", "accent": "Indian English"},
  {"file": "tt02.wav", "sentence_id": "tt02", "speaker": "speaker-1", "accent": "Indian English"}
]
```

- Run: `cd backend && python -m eval.run_term_wer`

Ideally record each sentence with 2-3 speakers (different accents); the runner groups by speaker.

## Sentences (read naturally, like answering an interview question)

1. In Kubernetes I ran the gRPC microservices behind an ingress controller with mutual TLS, horizontal pod autoscaling, liveness and readiness probes, and a PodDisruptionBudget.
2. The Postgres query was doing a sequential scan, so I added a composite B-tree index, rewrote the join as a CTE, and checked the EXPLAIN ANALYZE plan for the nested loop.
3. We used Kafka with idempotent producers and exactly-once semantics, partitioned by tenant ID, and monitored consumer lag with Prometheus and Grafana.
4. For the React dashboard I memoized the selector, moved the fetch into a server component, and fixed the stale closure in the useEffect dependency array.
5. I implemented a token bucket rate limiter in Redis using a Lua script for atomicity, sharded the keys, and returned HTTP 429 with a Retry-After header.
6. The Docker image was multi-stage, pinned to a digest, scanned with Trivy in the CI pipeline, and deployed with a Helm chart using a rolling update strategy.
7. On the FastAPI service I added Pydantic validation, structured logging with OpenTelemetry traces, and a circuit breaker around the downstream httpx client.
8. The vector search used Qdrant with HNSW indexing, cosine similarity, metadata filtering, and a reranker on the top-k results to cut hallucinations.
9. I fine-tuned the Whisper model with LoRA on an A100, tracked the runs in Weights and Biases, and evaluated word error rate on a held-out test set.
10. The Terraform module provisioned an S3 bucket with server-side encryption, an IAM role with least privilege, and a CloudWatch alarm on the Lambda concurrency limit.
