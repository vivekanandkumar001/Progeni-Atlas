"""
Progeni Atlas — Recruiter Competency Taxonomy, Role Blueprints & Rubric Constants
=================================================================================
Pure constants & validators shared cleanly across recruiter route modules.
"""
from __future__ import annotations

from typing import Any

STANDARD_COMPETENCY_TAXONOMY = [
    {
        "id": "technicalDepth",
        "name": "Technical Depth & Execution",
        "category": "Coding & Language Mastery",
        "description": "Evaluates candidate's fluency in idiomatic language patterns, data structure selection, memory management, and code hygiene.",
        "defaultWeight": 40,
        "positiveSignals": [
            "Selects optimal data structures (e.g., hash sets, priority queues, binary trees) based on access patterns",
            "Writes clean, idiomatic code with appropriate modularization and separation of concerns",
            "Demonstrates precise language fluency without relying on boilerplate lookups",
        ],
        "redFlags": [
            "Inefficient data structure choices (e.g., O(N) array scans instead of O(1) hash lookups)",
            "Messy monolithic functions with global state pollution or hardcoded magic constants",
            "Inability to write basic syntax without extensive hints",
        ],
        "levelBenchmarks": {
            "Junior": "Basic syntax fluency, writes working functional loops, understands fundamental primitive types.",
            "Mid": "Writes idiomatic modular code, handles edge cases, leverages standard libraries efficiently.",
            "Senior": "Deep understanding of language runtime internals, memory allocations, and optimal algorithmic bounds.",
            "Lead": "Establishes company-wide coding guidelines, optimizes performance-critical paths, guides architectural rigor.",
        },
    },
    {
        "id": "systemArchitecture",
        "name": "System Architecture & Scalability",
        "category": "Engineering Architecture",
        "description": "Measures candidate's ability to design distributed, resilient systems with sound trade-off analysis (CAP theorem, caching, partitioning, failure domains).",
        "defaultWeight": 30,
        "positiveSignals": [
            "Proactively discusses trade-offs (latency vs throughput, consistency vs availability)",
            "Designs decoupled microservices with asynchronous event messaging and retry resilience",
            "Identifies single points of failure (SPOF) and incorporates automated health checks and fallbacks",
        ],
        "redFlags": [
            "Proposes naive monolithic designs without considering scale, backpressure, or network partitions",
            "Ignores database concurrency, locks, indexing, and connection pool saturation",
            "Over-engineers simple tasks with unnecessary distributed components",
        ],
        "levelBenchmarks": {
            "Junior": "Understands client-server separation, RESTful APIs, and basic relational schema design.",
            "Mid": "Designs decoupled services, implements caching strategies (Redis), and handles relational vs NoSQL trade-offs.",
            "Senior": "Architects high-availability multi-zone clusters, event-driven streaming (Kafka), and automated failovers.",
            "Lead": "Designs enterprise-scale multi-region topologies, defines governance, SLA/SLOs, and disaster recovery blueprints.",
        },
    },
    {
        "id": "problemSolving",
        "name": "Problem Solving & Algorithmic Logic",
        "category": "Algorithmic Reasoning",
        "description": "Assesses structured decomposition of ambiguous requirements, boundary condition handling, and Big-O time/space complexity optimization.",
        "defaultWeight": 15,
        "positiveSignals": [
            "Clarifies ambiguous constraints and boundary cases before writing implementation code",
            "Analyzes time and space complexity (Big-O) rigorously and optimizes initial brute-force solutions",
            "Systematically proves correctness by tracing edge cases (null inputs, empty arrays, integer overflows)",
        ],
        "redFlags": [
            "Jumps straight into coding without clarifying constraints, leading to false assumptions",
            "Unable to analyze Big-O complexity or unaware of quadratic time bottlenecks",
            "Applies random 'shotgun' trial-and-error fixes when hitting failing edge cases",
        ],
        "levelBenchmarks": {
            "Junior": "Solves standard linear/quadratic problems with basic algorithmic patterns.",
            "Mid": "Consistently analyzes Big-O complexity, breaks down multi-step logic, and handles common edge cases.",
            "Senior": "Navigates complex dynamic programming, graph traversals, and concurrency race conditions with ease.",
            "Lead": "Deconstructs highly ambiguous, open-ended technical problems into elegant, testable component hierarchies.",
        },
    },
    {
        "id": "communication",
        "name": "Communication & Collaboration",
        "category": "Team Engineering",
        "description": "Evaluates candidate's think-aloud problem-solving process, clarity in explaining technical trade-offs, and receptivity to feedback.",
        "defaultWeight": 15,
        "positiveSignals": [
            "Consistently thinks out loud, clearly explaining rationale, assumptions, and potential bottlenecks",
            "Listens actively to interviewer hints, asks clarifying questions, and course-corrects constructively",
            "Articulates complex architectural concepts with concise, professional terminology",
        ],
        "redFlags": [
            "Works in prolonged complete silence without sharing current thought process or assumptions",
            "Defensive or dismissive when receiving hints or constructive feedback on potential bugs",
            "Overly verbose and rambling without arriving at concrete engineering conclusions",
        ],
        "levelBenchmarks": {
            "Junior": "Listens politely, asks basic questions, and explains their immediate line-by-line code logic.",
            "Mid": "Clearly articulates design decisions, participates in constructive technical dialogue, and accepts hints.",
            "Senior": "Proactively drives collaborative technical consensus, defends trade-offs with empirical data, and communicates clearly.",
            "Lead": "Inspires confidence across cross-functional teams, mentors engineers, and clearly translates business needs into technical strategy.",
        },
    },
]

INDUSTRY_ROLE_BLUEPRINTS = [
    {
        "id": "fullstack",
        "title": "Full-Stack Software Engineer",
        "department": "Engineering",
        "targetLevel": "Senior",
        "description": "Balanced evaluation across front-to-back delivery, API design, data persistence, and interactive user experience.",
        "weights": {"technicalDepth": 35, "systemArchitecture": 25, "problemSolving": 20, "communication": 20},
        "skills": ["TypeScript", "React", "Node.js", "PostgreSQL", "REST/GraphQL", "Docker"],
        "recommendedInstructions": "Evaluate full-stack proficiency: clean component state management, typed backend contracts, database queries, and modular API design.",
    },
    {
        "id": "backend",
        "title": "Backend & Distributed Systems Engineer",
        "department": "Infrastructure",
        "targetLevel": "Senior",
        "description": "Deep focus on distributed concurrency, event streams, microservice fault tolerance, and high-throughput data layers.",
        "weights": {"technicalDepth": 35, "systemArchitecture": 35, "problemSolving": 20, "communication": 10},
        "skills": ["Go / Java / Python", "Distributed Systems", "Apache Kafka", "PostgreSQL / Redis", "gRPC", "Kubernetes"],
        "recommendedInstructions": "Emphasize distributed concurrency, network partition recovery, ACID vs BASE transactions, database indexing, and backpressure management.",
    },
    {
        "id": "frontend",
        "title": "Frontend Platform & UI Architect",
        "department": "Engineering",
        "targetLevel": "Senior",
        "description": "High focus on component hierarchy, client-side caching, rendering performance (Core Web Vitals), and accessibility.",
        "weights": {"technicalDepth": 40, "systemArchitecture": 20, "problemSolving": 20, "communication": 20},
        "skills": ["React / Next.js", "TypeScript", "Performance Optimization", "Web Vitals", "State Machines", "CSS Architecture"],
        "recommendedInstructions": "Probe client-side performance, state management trade-offs, bundle splitting, hydration latency, and modular component reusability.",
    },
    {
        "id": "devops",
        "title": "DevOps & Cloud Reliability Engineer (SRE)",
        "department": "Infrastructure",
        "targetLevel": "Senior",
        "description": "Strong architectural weighting on automated CI/CD pipelines, container orchestration, observability, and incident recovery.",
        "weights": {"technicalDepth": 30, "systemArchitecture": 40, "problemSolving": 15, "communication": 15},
        "skills": ["Kubernetes", "Terraform", "AWS / GCP", "CI/CD Pipelines", "Prometheus / Grafana", "Linux Systems"],
        "recommendedInstructions": "Focus on infrastructure-as-code, zero-downtime rolling deployments, chaos engineering, observability telemetry, and automated self-healing.",
    },
    {
        "id": "aiml",
        "title": "AI & Machine Learning Systems Engineer",
        "department": "AI Research",
        "targetLevel": "Senior",
        "description": "Focused on vector embeddings, LLM inference pipelines, model evaluation metrics, and low-latency feature stores.",
        "weights": {"technicalDepth": 40, "systemArchitecture": 25, "problemSolving": 25, "communication": 10},
        "skills": ["Python", "PyTorch / TensorFlow", "Vector Databases (Qdrant)", "LLM Fine-tuning", "FastAPI", "Model Serving"],
        "recommendedInstructions": "Test understanding of embedding pipelines, retrieval-augmented generation (RAG) latency bottlenecks, model quantization, and evaluation benchmarks.",
    },
]

DEFAULT_RUBRIC_WEIGHTS = {
    "technicalDepth": 40,
    "systemArchitecture": 30,
    "communication": 15,
    "problemSolving": 15,
}
RUBRIC_WEIGHT_KEYS = set(DEFAULT_RUBRIC_WEIGHTS)


def is_valid_rubric_weights(weights: Any) -> bool:
    """Shared server-side guard for rubric weight payloads."""
    return (
        isinstance(weights, dict)
        and set(weights.keys()) == RUBRIC_WEIGHT_KEYS
        and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
            for v in weights.values()
        )
        and abs(sum(weights.values()) - 100) <= 0.01
    )
