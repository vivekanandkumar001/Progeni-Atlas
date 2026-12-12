"""Prometheus-style counters/gauges for the agent runtime.

Dependency-free on purpose: one process-local registry rendered at /metrics.
Labels are sorted for stable output.
"""
from __future__ import annotations

from collections import defaultdict

Labels = tuple[tuple[str, str], ...]

# Millisecond latency buckets: fine-grained where voice turns live, coarse tail.
DEFAULT_BUCKETS = (50, 100, 200, 300, 500, 800, 1200, 2000, 3000, 5000, 8000, 13000, 20000, 60000)


class CounterRegistry:
    def __init__(self) -> None:
        self._counters: dict[tuple[str, Labels], float] = defaultdict(float)
        self._gauges: dict[tuple[str, Labels], float] = {}
        self._histograms: dict[tuple[str, Labels], dict] = {}

    @staticmethod
    def _labels(labels: dict) -> Labels:
        return tuple(sorted((str(key), str(value)) for key, value in labels.items()))

    def inc(self, name: str, amount: float = 1, **labels) -> None:
        self._counters[(name, self._labels(labels))] += amount

    def gauge(self, name: str, value: float, **labels) -> None:
        self._gauges[(name, self._labels(labels))] = value

    def observe(self, name: str, value: float, *, buckets=DEFAULT_BUCKETS, **labels) -> None:
        """Record one sample in a Prometheus-style cumulative histogram."""
        key = (name, self._labels(labels))
        hist = self._histograms.setdefault(
            key, {"buckets": defaultdict(int), "sum": 0.0, "count": 0}
        )
        sample = float(value)
        for bound in buckets:
            if sample <= bound:
                hist["buckets"][bound] += 1
        hist["buckets"]["+Inf"] += 1
        hist["sum"] += sample
        hist["count"] += 1

    def value(self, name: str, **labels) -> float:
        key = (name, self._labels(labels))
        return self._counters.get(key, self._gauges.get(key, 0.0))

    def render(self) -> str:
        lines: list[str] = []
        for (name, labels), value in sorted(self._counters.items()):
            lines.append(f"progeni_{name}{_format_labels(labels)} {value:g}")
        for (name, labels), value in sorted(self._gauges.items()):
            lines.append(f"progeni_{name}{_format_labels(labels)} {value:g}")
        for (name, labels), hist in sorted(self._histograms.items()):
            for bound, count in hist["buckets"].items():
                bucket_labels = tuple(sorted(labels + (("le", str(bound)),)))
                lines.append(f"progeni_{name}_bucket{_format_labels(bucket_labels)} {count:g}")
            lines.append(f"progeni_{name}_sum{_format_labels(labels)} {hist['sum']:g}")
            lines.append(f"progeni_{name}_count{_format_labels(labels)} {hist['count']:g}")
        return "\n".join(lines) + ("\n" if lines else "")

    def snapshot(self) -> dict:
        return {
            "counters": {f"{name}{_format_labels(labels)}": value for (name, labels), value in self._counters.items()},
            "gauges": {f"{name}{_format_labels(labels)}": value for (name, labels), value in self._gauges.items()},
            "histograms": {
                f"{name}{_format_labels(labels)}": {
                    "buckets": dict(hist["buckets"]),
                    "sum": hist["sum"],
                    "count": hist["count"],
                }
                for (name, labels), hist in self._histograms.items()
            },
        }


def _format_labels(labels: Labels) -> str:
    if not labels:
        return ""
    body = ",".join(f'{key}="{value}"' for key, value in labels)
    return "{" + body + "}"


METRICS = CounterRegistry()
