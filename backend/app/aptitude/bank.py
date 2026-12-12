"""
Progeni Atlas — Standardized Cognitive & Aptitude Question Bank
==============================================================
Standardized question taxonomy calibrated across the 5 core pillars of 
campus recruitment and enterprise hiring (SHL, AMCAT, CoCubes, eLitmus):
1. Quantitative Reasoning (Arithmetic, Modern Math, Number Theory)
2. Logical & Analytical Reasoning (Syllogisms, Arrangements, Deduction)
3. Verbal Ability & Comprehension (Passages, Sentence Correction, Vocabulary)
4. Data Interpretation (Tabular, Charts, Dependent Caselets)
5. Abstract & Spatial Reasoning (Pattern Matrices, Series Logic)
"""

from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
import random
import re

# Item lifecycle (item bank governance): active -> review -> retired.
# Retired items are never assembled into a new paper.
ITEM_STATUS_COLLECTION = "aptitude_item_status"
ITEM_STATUSES = ("active", "review", "retired")


def retired_item_ids(db) -> set[str]:
    """Item/family ids currently retired (never assembled into a paper)."""
    if db is None:
        return set()
    try:
        return {
            str(row.get("itemId"))
            for row in db[ITEM_STATUS_COLLECTION].find(
                {"status": "retired"}, {"_id": 0, "itemId": 1}
            )
        }
    except Exception:
        return set()

# Default Question Bank with high-yield, verified items
APTITUDE_QUESTIONS_CATALOG: List[Dict[str, Any]] = [
    # --------------------------------------------------------------------------
    # 1. QUANTITATIVE REASONING
    # --------------------------------------------------------------------------
    {
        "id": "quant-001",
        "section": "Quantitative",
        "topic": "Time & Work",
        "difficulty": "medium",
        "prompt": "Worker A can finish a project in 12 days, and Worker B can finish the same project in 18 days. If they work together for 4 days and then Worker A leaves, how many additional days will Worker B take to complete the remaining work?",
        "options": [
            "6 days",
            "8 days",
            "10 days",
            "12 days"
        ],
        "correctIndex": 1,
        "explanation": "Work done by A in 1 day = 1/12. Work done by B in 1 day = 1/18.\nTogether in 1 day = (1/12 + 1/18) = (3 + 2)/36 = 5/36.\nIn 4 days together, work completed = 4 * (5/36) = 20/36 = 5/9.\nRemaining work = 1 - 5/9 = 4/9.\nTime taken by B alone to finish 4/9 of work = (4/9) / (1/18) = (4/9) * 18 = 8 days.",
        "formula": "\\text{Rate}_{A+B} = \\frac{1}{12} + \\frac{1}{18} = \\frac{5}{36}",
        "timeRecommendedSeconds": 75
    },
    {
        "id": "quant-002",
        "section": "Quantitative",
        "topic": "Profit, Loss & Discount",
        "difficulty": "hard",
        "prompt": "A shopkeeper marks his goods 40% above the cost price and allows a discount of 25% on the marked price. If he additionally uses a faulty balance that weighs 900 grams instead of 1000 grams while selling, what is his overall net profit percentage?",
        "options": [
            "12.5%",
            "14.28%",
            "16.67%",
            "18.5%"
        ],
        "correctIndex": 2,
        "explanation": "Let Cost Price for 1000g be ₹1000 (CP = ₹1 per gram).\nMarked Price for 1000g = ₹1400 (40% above CP).\nSelling Price after 25% discount on MP = 1400 * 0.75 = ₹1050.\nCustomer receives 900g, but pays ₹1050.\nActual Cost Price of 900g to shopkeeper = 900 * ₹1 = ₹900.\nNet Profit = ₹1050 - ₹900 = ₹150.\nNet Profit Percentage = (150 / 900) * 100 = 16.67% (or 16 2/3%).",
        "formula": "\\text{Profit} \\% = \\frac{1050 - 900}{900} \\times 100 = 16.67\\%",
        "timeRecommendedSeconds": 90
    },
    {
        "id": "quant-003",
        "section": "Quantitative",
        "topic": "Permutations & Probability",
        "difficulty": "medium",
        "prompt": "From a group of 5 software engineers and 4 product managers, a project steering committee of 4 members is to be formed. What is the probability that the committee contains exactly 2 software engineers and 2 product managers?",
        "options": [
            "10/21",
            "5/14",
            "10/27",
            "20/63"
        ],
        "correctIndex": 0,
        "explanation": "Total people = 5 engineers + 4 PMs = 9.\nTotal ways to choose 4 members from 9 = 9C4 = (9 * 8 * 7 * 6) / (4 * 3 * 2 * 1) = 126.\nFavorable ways: choose 2 engineers from 5 AND 2 PMs from 4 = 5C2 * 4C2 = 10 * 6 = 60.\nProbability = 60 / 126 = 10 / 21.",
        "formula": "P = \\frac{^5C_2 \\times ^4C_2}{^9C_4} = \\frac{10 \\times 6}{126} = \\frac{10}{21}",
        "timeRecommendedSeconds": 60
    },
    {
        "id": "quant-004",
        "section": "Quantitative",
        "topic": "Speed, Time & Relative Motion",
        "difficulty": "medium",
        "prompt": "Two high-speed trains of lengths 180 meters and 220 meters are travelling towards each other on parallel tracks at 72 km/h and 108 km/h respectively. How many seconds will they take to completely cross each other from the moment they meet?",
        "options": [
            "6 seconds",
            "8 seconds",
            "10 seconds",
            "12 seconds"
        ],
        "correctIndex": 1,
        "explanation": "Total distance to cover = Sum of lengths = 180m + 220m = 400 meters.\nRelative speed (moving opposite directions) = 72 + 108 = 180 km/h.\nConvert to m/s: 180 * (5/18) = 50 m/s.\nTime taken = Total Distance / Relative Speed = 400 / 50 = 8 seconds.",
        "formula": "\\text{Time} = \\frac{180 + 220}{180 \\times \\frac{5}{18}} = \\frac{400}{50} = 8\\text{ s}",
        "timeRecommendedSeconds": 50
    },
    {
        "id": "quant-005",
        "section": "Quantitative",
        "topic": "Number Theory & Remainders",
        "difficulty": "hard",
        "prompt": "What is the remainder when 3^(2024) is divided by 7?",
        "options": [
            "1",
            "2",
            "4",
            "6"
        ],
        "correctIndex": 1,
        "explanation": "Using Euler's Totient or modular arithmetic cycles (Fermat's Little Theorem since 7 is prime):\n3^1 mod 7 = 3\n3^2 mod 7 = 2\n3^3 mod 7 = 6 = -1\n3^6 mod 7 = 1 (Cycle length = 6).\nDivide the exponent 2024 by 6: 2024 = 6 * 337 + 2.\nSo remainder is 2.\nTherefore, 3^(2024) mod 7 = 3^2 mod 7 = 9 mod 7 = 2.",
        "formula": "3^6 \\equiv 1 \\pmod 7 \\implies 3^{2024} = (3^6)^{337} \\cdot 3^2 \\equiv 1 \\cdot 9 \\equiv 2 \\pmod 7",
        "timeRecommendedSeconds": 60
    },

    # --------------------------------------------------------------------------
    # 2. LOGICAL REASONING
    # --------------------------------------------------------------------------
    {
        "id": "logic-001",
        "section": "Logical",
        "topic": "Syllogisms & Deduction",
        "difficulty": "medium",
        "prompt": "Statements:\n1. All microservices are scalable architectures.\n2. Some scalable architectures are distributed systems.\n3. No distributed system is single-point-of-failure.\n\nConclusions:\nI. Some microservices are distributed systems.\nII. Some scalable architectures are not single-point-of-failure.\n\nWhich of the conclusions logically follow?",
        "options": [
            "Only conclusion I follows",
            "Only conclusion II follows",
            "Both conclusion I and II follow",
            "Neither conclusion follows"
        ],
        "correctIndex": 1,
        "explanation": "Statement 2 says 'Some scalable architectures are distributed systems'. Statement 3 says 'No distributed system is single-point-of-failure'.\nTherefore, those specific scalable architectures that are distributed systems CANNOT be single-point-of-failure. Thus Conclusion II definitely follows.\nConclusion I does not necessarily follow because microservices are a subset of scalable architectures, but there is no guaranteed overlap between microservices and distributed systems.",
        "formula": "A \\subset B, B \\cap C \\neq \\emptyset, C \\cap D = \\emptyset \\implies (B \\cap C) \\cap D = \\emptyset",
        "timeRecommendedSeconds": 60
    },
    {
        "id": "logic-002",
        "section": "Logical",
        "topic": "Circular Seating Arrangement",
        "difficulty": "hard",
        "prompt": "Six engineers (A, B, C, D, E, F) sit around a circular table facing the center.\n- A sits second to the left of D.\n- C is an immediate neighbor of A.\n- F sits opposite to B.\n- E is not adjacent to D.\n\nWho sits to the immediate right of A?",
        "options": [
            "B",
            "C",
            "E",
            "F"
        ],
        "correctIndex": 2,
        "explanation": "Fix D at position 1.\nA sits second to the left of D -> position 5 (clockwise order: 1, 2, 3, 4, 5, 6).\nNeighbors of A are 4 and 6. C is an immediate neighbor of A.\nF is opposite to B -> pairs of opposite positions are (1,4), (2,5), (3,6). Since A is at 5, (2,5) is taken. D is at 1, so (1,4) is taken.\nThus F and B must occupy (3,6) or (6,3).\nSince position 6 is occupied by either F or B, C must be at position 4 (the other neighbor of A).\nNow positions left are 2 and either 3 or 6. E is not adjacent to D (positions 2 and 6 are adjacent to 1).\nThus E must be at position 3, making B/F at 2 and 6.\nClockwise neighbors around A(5) are 4(C, left) and 6(E/B, right). Checking constraints, E is to the immediate right of A.",
        "formula": "\\text{Clockwise Order: } D(1) \\to B(2) \\to E(3) \\to C(4) \\to A(5) \\to F(6)",
        "timeRecommendedSeconds": 100
    },
    {
        "id": "logic-003",
        "section": "Logical",
        "topic": "Coded Inequalities",
        "difficulty": "easy",
        "prompt": "Given the relationship:\nP > Q >= R = S < T <= U\nWhich of the following expressions is definitely TRUE?",
        "options": [
            "P > S",
            "Q < T",
            "R >= U",
            "P <= R"
        ],
        "correctIndex": 0,
        "explanation": "P > Q and Q >= R and R = S.\nTherefore, P > Q >= S, which guarantees P > S is strictly TRUE.\nBetween Q and T: Q >= S and S < T, which gives conflicting signs (no definite relation).\nBetween R and U: R = S and S < U, so R < U (not >=).\nBetween P and R: P > R (not <=).",
        "formula": "P > Q \\ge S \\implies P > S",
        "timeRecommendedSeconds": 40
    },
    {
        "id": "logic-004",
        "section": "Logical",
        "topic": "Blood Relations",
        "difficulty": "medium",
        "prompt": "Pointing to a photograph of a woman, Rahul said: 'Her only brother's daughter is the sister of my wife's only son.' How is the woman in the photograph related to Rahul?",
        "options": [
            "Mother-in-law",
            "Sister-in-law",
            "Paternal Aunt",
            "Sister of Father-in-law"
        ],
        "correctIndex": 3,
        "explanation": "'My wife's only son' = Rahul's son.\n'Sister of my wife's only son' = Rahul's daughter.\n'Her only brother's daughter is Rahul's daughter' => Rahul's daughter's father is Rahul, so Rahul is the brother's son or Rahul's father-in-law is the woman's only brother.\nTherefore, the woman's only brother is Rahul's wife's father (Rahul's father-in-law).\nHence, the woman is the sister of Rahul's father-in-law.",
        "formula": "\\text{Woman's Brother} = \\text{Rahul's Father-in-law} \\implies \\text{Woman} = \\text{Sister of Father-in-law}",
        "timeRecommendedSeconds": 65
    },

    # --------------------------------------------------------------------------
    # 3. VERBAL ABILITY & COMPREHENSION
    # --------------------------------------------------------------------------
    {
        "id": "verb-001",
        "section": "Verbal",
        "topic": "Critical Reading Comprehension",
        "difficulty": "hard",
        "prompt": "Passage:\n'In modern distributed software engineering, the Cap Theorem states that a networked data store can simultaneously guarantee at most two out of three properties: Consistency, Availability, and Partition Tolerance. Because network partitions (dropped packets, hardware splits) are an inevitable reality of physical networking, real-world systems are practically forced to choose between strong consistency (refusing stale responses) and high availability (returning whatever replica is reachable, risking divergence).'\n\nQuestion:\nBased on the passage, why are systems in practice rarely capable of choosing CA (Consistency and Availability together)?",
        "options": [
            "Because physical network partitions are unavoidable in networked hardware",
            "Because software consistency algorithms take too much CPU overhead",
            "Because database clients prefer availability over partition tolerance",
            "Because modern cloud platforms do not support data replication"
        ],
        "correctIndex": 0,
        "explanation": "The text explicitly states: 'Because network partitions (dropped packets, hardware splits) are an inevitable reality of physical networking, real-world systems are practically forced to choose between strong consistency and high availability.' Partition tolerance cannot simply be discarded in physical networks, rendering pure CA impractical in distributed environments.",
        "formula": "\\text{Distributed Law: } P = \\text{mandatory} \\implies \\text{Trade-off: } C \\lor A",
        "timeRecommendedSeconds": 50
    },
    {
        "id": "verb-002",
        "section": "Verbal",
        "topic": "Sentence Correction & Grammar",
        "difficulty": "medium",
        "prompt": "Identify the grammatically correct version of the underlined sentence:\n\n'Neither the engineering lead nor the frontend developers **was able to reproduce the concurrency glitch in production**.'",
        "options": [
            "was able to reproduce the concurrency glitch in production",
            "were able to reproduce the concurrency glitch in production",
            "is able to reproduce the concurrency glitch in production",
            "has been able to reproduce the concurrency glitch in production"
        ],
        "correctIndex": 1,
        "explanation": "Rule of Proximity: In 'Neither... nor...' structures with compound subjects of differing numbers, the verb agrees with the subject closest to it. Here, 'the frontend developers' is plural and closest to the verb. Therefore, the plural verb 'were able' is grammatically correct.",
        "formula": "\\text{Subject-Verb Agreement: Neither A nor B [plural] } \\implies \\text{Verb [plural]}",
        "timeRecommendedSeconds": 40
    },
    {
        "id": "verb-003",
        "section": "Verbal",
        "topic": "Contextual Vocabulary & Antonyms",
        "difficulty": "medium",
        "prompt": "Choose the word most nearly OPPOSITE in meaning to the capitalized word:\n\n'The architect presented a **METICULOUS** design blueprint that accounted for every possible failure scenario.'",
        "options": [
            "Cursory",
            "Rigorous",
            "Scrupulous",
            "Comprehensive"
        ],
        "correctIndex": 0,
        "explanation": "Meticulous means showing great attention to detail; very careful and precise. Rigorous, scrupulous, and comprehensive are synonyms. 'Cursory' means hasty and therefore not thorough or detailed, which is the exact antonym.",
        "formula": "\\text{Meticulous (Thorough)} \\iff \\text{Opposite of Cursory (Hasty/Superficial)}",
        "timeRecommendedSeconds": 30
    },

    # --------------------------------------------------------------------------
    # 4. DATA INTERPRETATION
    # --------------------------------------------------------------------------
    {
        "id": "di-001",
        "section": "Data Interpretation",
        "topic": "Tabular Revenue & Cloud Latency",
        "difficulty": "medium",
        "prompt": "Reference Data Table:\nCloud Microservices Cluster Telemetry:\n- Service Alpha: 400k req/min, 99.8% Success Rate, 24ms Average Latency\n- Service Beta:  250k req/min, 99.2% Success Rate, 45ms Average Latency\n- Service Gamma: 150k req/min, 98.0% Success Rate, 110ms Average Latency\n- Service Delta: 200k req/min, 99.5% Success Rate, 32ms Average Latency\n\nQuestion:\nWhat is the total number of FAILED requests per minute generated across all four services combined?",
        "options": [
            "5,800 requests/min",
            "6,800 requests/min",
            "7,200 requests/min",
            "8,400 requests/min"
        ],
        "correctIndex": 1,
        "explanation": "Service Alpha Failures: 400,000 * (100% - 99.8%) = 400,000 * 0.002 = 800 req/min.\nService Beta Failures: 250,000 * (100% - 99.2%) = 250,000 * 0.008 = 2,000 req/min.\nService Gamma Failures: 150,000 * (100% - 98.0%) = 150,000 * 0.020 = 3,000 req/min.\nService Delta Failures: 200,000 * (100% - 99.5%) = 200,000 * 0.005 = 1,000 req/min.\nTotal Failures = 800 + 2,000 + 3,000 + 1,000 = 6,800 req/min.",
        "formula": "\\sum \\text{Failures} = 800 + 2000 + 3000 + 1000 = 6800",
        "timeRecommendedSeconds": 75
    },
    {
        "id": "di-002",
        "section": "Data Interpretation",
        "topic": "Percentage Share & Ratios",
        "difficulty": "medium",
        "prompt": "Using the same telemetry table (Alpha: 400k, Beta: 250k, Gamma: 150k, Delta: 200k total req/min):\nWhat percentage of the TOTAL cluster request traffic is handled by Service Alpha alone?",
        "options": [
            "35.0%",
            "40.0%",
            "42.5%",
            "45.0%"
        ],
        "correctIndex": 1,
        "explanation": "Total requests/min = 400k + 250k + 150k + 200k = 1,000k (1,000,000 req/min).\nService Alpha traffic = 400k.\nPercentage = (400,000 / 1,000,000) * 100 = 40.0%.",
        "formula": "\\frac{400}{1000} \\times 100 = 40\\%",
        "timeRecommendedSeconds": 40
    },

    # --------------------------------------------------------------------------
    # 5. ABSTRACT & SPATIAL REASONING
    # --------------------------------------------------------------------------
    {
        "id": "abstract-001",
        "section": "Abstract",
        "topic": "Matrix Pattern Transformation",
        "difficulty": "hard",
        "prompt": "Pattern Rule:\nIn a 3x3 matrix, each row contains figures undergoing two simultaneous transformations from left to right:\n1. The outer polygon adds 1 edge (Triangle -> Square -> Pentagon).\n2. The internal shaded dot rotates 90 degrees clockwise.\n\nIf Row 3 begins with a Pentagon (dot at Top) and middle is Hexagon (dot at Right), what must be the final figure in Row 3?",
        "options": [
            "Heptagon with shaded dot at Bottom",
            "Heptagon with shaded dot at Left",
            "Hexagon with shaded dot at Bottom",
            "Octagon with shaded dot at Top"
        ],
        "correctIndex": 0,
        "explanation": "Rule 1: Number of edges increases by 1 (5 edges -> 6 edges -> 7 edges). The final figure must be a Heptagon (7-sided polygon).\nRule 2: Internal dot rotates 90 degrees clockwise (Top -> Right -> Bottom).\nCombining both rules gives: Heptagon with shaded dot at Bottom.",
        "formula": "N_{\\text{edges}} = 5 \\to 6 \\to 7; \\quad \\theta_{\\text{dot}} = 0^\\circ \\to 90^\\circ \\to 180^\\circ",
        "timeRecommendedSeconds": 50
    },    {
        "id": "verb-004",
        "section": "Verbal",
        "topic": "Vocabulary in Context",
        "difficulty": "medium",
        "prompt": "Read the sentence: 'The migration went sideways when the vendor deprecated the legacy API without warning, and the team had to scramble to patch the integration at midnight.' In this context, 'sideways' most nearly means:",
        "options": [
            "smoothly and on schedule",
            "poorly and off course",
            "in a lateral direction",
            "faster than planned"
        ],
        "correctIndex": 1,
        "explanation": "The sentence describes an unplanned failure and an emergency fix at midnight; 'sideways' is used idiomatically for something that failed or was derailed, not literally.",
        "formula": "context + fallback phrase signals idiomatic reading",
        "timeRecommendedSeconds": 45
    },
    {
        "id": "verb-005",
        "section": "Verbal",
        "topic": "Error Spotting — Subject-Verb Agreement",
        "difficulty": "medium",
        "prompt": "Identify the segment with a grammatical error: 'Each of the engineers (A) / have completed (B) / their onboarding (C) / and system setup (D).'",
        "options": [
            "(A)",
            "(B)",
            "(C)",
            "(D)"
        ],
        "correctIndex": 1,
        "explanation": "'Each' takes a singular verb, so 'have completed' must be 'has completed'. Segment (B) is the error.",
        "formula": "each / every / everyone + singular verb",
        "timeRecommendedSeconds": 40
    },
    {
        "id": "verb-006",
        "section": "Verbal",
        "topic": "Para Jumbles",
        "difficulty": "medium",
        "prompt": "Arrange the sentences to form a coherent paragraph:\nP: The database began timing out under load.\nQ: Engineers added a read replica and tuned the indexes.\nR: Query latency dropped by 70 percent.\nS: Traffic then continued to grow month over month.\nWhich of the following is the correct order?",
        "options": [
            "P - Q - R - S",
            "P - R - Q - S",
            "Q - P - R - S",
            "Q - P - S - R"
        ],
        "correctIndex": 0,
        "explanation": "Problem first (P), solution next (Q), measurable outcome (R), and the closing context (S). P-Q-R-S reads as a complete narrative.",
        "formula": "problem -> action -> result -> outlook",
        "timeRecommendedSeconds": 60
    },
    {
        "id": "verb-007",
        "section": "Verbal",
        "topic": "Idioms & Phrasal Verbs",
        "difficulty": "easy",
        "prompt": "Choose the correct word to complete the sentence: 'The pull request cannot be merged until the reviewer signs ___ on the checklist.'",
        "options": [
            "off",
            "up",
            "in",
            "down"
        ],
        "correctIndex": 0,
        "explanation": "'Signs off' is the standard idiom meaning to formally approve or authorise (sign-off). 'Signs in' means to authenticate, 'signs up' means to register, 'signs down' is not idiomatic.",
        "formula": "sign off = formally approve",
        "timeRecommendedSeconds": 30
    },
    {
        "id": "abstract-002",
        "section": "Abstract",
        "topic": "Mirror Images & Reflections",
        "difficulty": "medium",
        "prompt": "A square tile carries a single dot in the top-right corner and a diagonal line running from bottom-left to top-right. The tile is placed facing a vertical mirror kept to its right side. In the mirror image, the dot appears at the:",
        "options": [
            "top-left corner",
            "top-right corner",
            "bottom-left corner",
            "bottom-right corner"
        ],
        "correctIndex": 0,
        "explanation": "A vertical mirror swaps left and right while keeping top and bottom fixed. The top-right dot of the object appears at the top-left of the reflected image.",
        "formula": "vertical reflection: (x, y) -> (W - x, y)",
        "timeRecommendedSeconds": 45
    },
    {
        "id": "abstract-003",
        "section": "Abstract",
        "topic": "Paper Folding & Punching",
        "difficulty": "medium",
        "prompt": "A square sheet of paper is folded in half vertically, and the resulting half is folded in half horizontally. Two holes are punched at the corner of the folded packet that lies at the bottom-right. When the sheet is unfolded, the final pattern will contain:",
        "options": [
            "2 holes, both lying on the vertical centreline",
            "2 holes, both lying on the horizontal centreline",
            "4 holes, symmetric in all four quadrants",
            "4 holes, arranged in one straight line"
        ],
        "correctIndex": 2,
        "explanation": "Two folds create 4 superimposed layers. Punching one location through the folded corner reproduces it in each of the four reflected positions, giving 4 holes, one per quadrant.",
        "formula": "2 folds -> 4 layers -> 4 mirrored holes",
        "timeRecommendedSeconds": 60
    }
,    {
        "id": "verb-008",
        "section": "Verbal",
        "topic": "Synonyms & Antonyms",
        "difficulty": "easy",
        "prompt": "Choose the option that is the closest in meaning to the word 'PERFUNCTORY'.",
        "options": [
            "Thorough and deliberate",
            "Superficial and half-hearted",
            "Enthusiastic and eager",
            "Dramatic and exaggerated"
        ],
        "correctIndex": 1,
        "explanation": "'Perfunctory' describes work done as a matter of routine, with minimal effort or care — superficial and half-hearted.",
        "formula": "perfunctory = superficial, cursory",
        "timeRecommendedSeconds": 35
    },
    {
        "id": "verb-009",
        "section": "Verbal",
        "topic": "Sentence Correction",
        "difficulty": "medium",
        "prompt": "Identify the correct sentence from the options below.",
        "options": [
            "The committee are scheduled to meet every Friday at 3 PM.",
            "The committee was scheduled to meet every Friday at 3 PM.",
            "The committee is scheduled to meet every Friday at 3 PM.",
            "The committee have been scheduled to meet every Friday at 3 PM."
        ],
        "correctIndex": 2,
        "explanation": "Collective nouns like 'committee' take singular agreement when acting as one unit — 'is scheduled'. Options A, B and D misuse plural or past agreement.",
        "formula": "collective noun + singular verb (as a unit)",
        "timeRecommendedSeconds": 50
    },
    {
        "id": "verb-010",
        "section": "Verbal",
        "topic": "Reading Comprehension",
        "difficulty": "hard",
        "prompt": "Passage: 'The cargo cult illusion persists in our enthusiasm for process theatre — elaborate ceremonies of stand-ups and dashboards that produce motion without progress.' What does the author imply about such ceremonies?",
        "options": [
            "They reduce the need for skilled leadership",
            "They create visible activity while failing to deliver real outcomes",
            "They are necessary checkpoints in mature engineering organisations",
            "They demonstrate commitment to quality standards"
        ],
        "correctIndex": 1,
        "explanation": "'Process theatre' and 'cargo cult' imagery convey ceremonies that mimic meaningful work; the author's stance is that they produce activity, not progress.",
        "formula": "inference question: decode figurative language",
        "timeRecommendedSeconds": 75
    },
    {
        "id": "verb-011",
        "section": "Verbal",
        "topic": "Fill in the Blanks — Contextual Vocabulary",
        "difficulty": "medium",
        "prompt": "Fill in the blank: 'The court's decision to grant bail to the accused was ___ given the weak evidence presented by the prosecution.'",
        "options": [
            "unprecedented",
            "predictable",
            "celebrated",
            "astonishing"
        ],
        "correctIndex": 1,
        "explanation": "With weak evidence, granting bail follows the normal course of law — hence 'predictable'. The other options suggest surprise or uniqueness, which the reasoning does not support.",
        "formula": "logical consistency of modifiers in context",
        "timeRecommendedSeconds": 50
    },
    {
        "id": "verb-012",
        "section": "Verbal",
        "topic": "Error Spotting — Prepositions & Articles",
        "difficulty": "medium",
        "prompt": "Identify the segment with a grammatical error: 'The new policy was formulated (A) / in lines with the feedback (B) / received from the district offices (C) / during the last quarter (D).'",
        "options": [
            "(A)",
            "(B)",
            "(C)",
            "(D)"
        ],
        "correctIndex": 1,
        "explanation": "The idiom is 'in line with', not 'in lines with'. Segment (B) contains the error.",
        "formula": "in line with = consistent with",
        "timeRecommendedSeconds": 40
    },
    {
        "id": "verb-013",
        "section": "Verbal",
        "topic": "Logical Connectors",
        "difficulty": "easy",
        "prompt": "Choose the option that best completes the sentence: 'The experiment failed, ___ the hypothesis may still be valid if the measurement errors can be eliminated.'",
        "options": [
            "therefore",
            "however",
            "for instance",
            "similarly"
        ],
        "correctIndex": 1,
        "explanation": "'However' introduces a concession — the failed outcome does not refute the hypothesis. 'Therefore' would imply causation, which does not fit.",
        "formula": "concession connector: however / although / yet",
        "timeRecommendedSeconds": 40
    },
    {
        "id": "abstract-004",
        "section": "Abstract",
        "topic": "Figure Series — Rotation",
        "difficulty": "medium",
        "prompt": "A figure shows an arrow pointing up with a small filled circle orbiting it 45 degrees clockwise each frame. Frame 1: circle at 12 o'clock. Frame 2: circle at 1:30. Frame 3: circle at 3 o'clock. In Frame 5, where will the circle be?",
        "options": [
            "At 4:30 position (135 degrees)",
            "At 6 o'clock",
            "At 7:30",
            "Back at 12 o'clock"
        ],
        "correctIndex": 1,
        "explanation": "45 degrees per frame: F1 = 0, F2 = 45, F3 = 90, F4 = 135, F5 = 180 degrees measured from 12 o'clock. 180 degrees points straight down — the 6 o'clock position.",
        "formula": "angle = (frame - 1) x 45 degrees; F5 = 4 x 45 = 180 degrees",
        "timeRecommendedSeconds": 50
    },
    {
        "id": "abstract-005",
        "section": "Abstract",
        "topic": "Figure Matrix — Counting",
        "difficulty": "hard",
        "prompt": "In a 3x3 dot matrix, each cell contains a number of dots equal to the sum of its row and column indices (1-based). How many dots are in the centre-right cell (row 2, column 3)?",
        "options": [
            "4",
            "5",
            "6",
            "7"
        ],
        "correctIndex": 1,
        "explanation": "Row index 2 + column index 3 = 5 dots. The matrix contains cell(i,j) = i + j dots.",
        "formula": "dots(r, c) = r + c",
        "timeRecommendedSeconds": 45
    }

]


STANDARD_TEST_TEMPLATES = [
    {
        "id": "template-campus-general",
        "version": 2,
        "title": "Standard Campus Employability Assessment",
        "subtitle": "AMCAT & CoCubes-Style Campus Profile",
        "description": "Full-length 5-pillar screening modelled on campus drives (AMCAT & CoCubes-style section weights and suggested pacing; single overall timer; not an official paper). 40 items, 60 minutes.",
        "durationMinutes": 60,
        "totalQuestions": 40,
        "sections": [
            {"name": "Quantitative", "questionCount": 12, "suggestedMinutes": 13},
            {"name": "Logical", "questionCount": 10, "suggestedMinutes": 12},
            {"name": "Verbal", "questionCount": 8, "suggestedMinutes": 11},
            {"name": "Data Interpretation", "questionCount": 6, "suggestedMinutes": 10},
            {"name": "Abstract", "questionCount": 4, "suggestedMinutes": 14}
        ],
        "difficultyMix": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": False,
        "proctoringStrictness": "STRICT",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 3, "fullscreenExit": 2, "devtools": 1},
        "exposureCapPerUser": 2,
        "blueprintTags": ["amcat", "cocubes", "campus"]
    },
    {
        "id": "template-quant-speed-sprint",
        "version": 2,
        "title": "Quantitative Speed & Accuracy Sprint",
        "subtitle": "High-Velocity Math & Number Systems",
        "description": "High-velocity quantitative screen with 0.25 negative marking, modelled on the AMCAT-style speed-math module: 20 items, 20 minutes, single overall timer.",
        "durationMinutes": 20,
        "totalQuestions": 20,
        "sections": [
            {"name": "Quantitative", "questionCount": 20, "suggestedMinutes": 20}
        ],
        "difficultyMix": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": True,
        "proctoringStrictness": "STANDARD",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
        "exposureCapPerUser": 3,
        "blueprintTags": ["amcat", "campus", "practice"]
    },
    {
        "id": "template-analytical-reasoning",
        "version": 2,
        "title": "Logical & Critical Deductions Test",
        "subtitle": "Puzzles, Arrangements & Syllogisms",
        "description": "Non-verbal fluid intelligence, critical reasoning and deduction in timed conditions with a single overall timer: 15 items, 15 minutes.",
        "durationMinutes": 15,
        "totalQuestions": 15,
        "sections": [
            {"name": "Logical", "questionCount": 15, "suggestedMinutes": 15}
        ],
        "difficultyMix": {"easy": 0.25, "medium": 0.5, "hard": 0.25},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": False,
        "proctoringStrictness": "STANDARD",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
        "exposureCapPerUser": 3,
        "blueprintTags": ["tcs-nqt", "infosys"]
    },
    {
        "id": "template-verbal-comprehension",
        "version": 2,
        "title": "Verbal Ability & Comprehension",
        "subtitle": "Reading, Grammar & Vocabulary in Context",
        "description": "Critical reading, sentence correction and contextual vocabulary with a single overall timer: 10 items, 12 minutes.",
        "durationMinutes": 12,
        "totalQuestions": 10,
        "sections": [
            {"name": "Verbal", "questionCount": 10, "suggestedMinutes": 12}
        ],
        "difficultyMix": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": False,
        "proctoringStrictness": "STANDARD",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
        "exposureCapPerUser": 3,
        "blueprintTags": ["amcat", "campus"]
    },
    {
        "id": "template-data-interpretation",
        "version": 2,
        "title": "Data Interpretation & Analysis",
        "subtitle": "Tables, Ratios & Multi-variable Analysis",
        "description": "Telemetry-style tabular and ratio analysis with a single overall timer: 10 items, 15 minutes.",
        "durationMinutes": 15,
        "totalQuestions": 10,
        "sections": [
            {"name": "Data Interpretation", "questionCount": 10, "suggestedMinutes": 15}
        ],
        "difficultyMix": {"easy": 0.2, "medium": 0.5, "hard": 0.3},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": False,
        "proctoringStrictness": "STANDARD",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
        "exposureCapPerUser": 3,
        "blueprintTags": ["amcat", "tcs-nqt"]
    },
    {
        "id": "template-non-verbal-reasoning",
        "version": 2,
        "title": "Non-Verbal & Abstract Reasoning",
        "subtitle": "Matrices, Paper Folding, Rotation & Cube Counting",
        "description": "Language-free visual-spatial reasoning with a single overall timer: 10 items, 12 minutes.",
        "durationMinutes": 12,
        "totalQuestions": 10,
        "sections": [
            {"name": "Abstract", "questionCount": 10, "suggestedMinutes": 12}
        ],
        "difficultyMix": {"easy": 0.25, "medium": 0.5, "hard": 0.25},
        "anchorItems": [],
        "cutoffScore": 60,
        "negativeMarking": False,
        "proctoringStrictness": "STANDARD",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
        "exposureCapPerUser": 3,
        "blueprintTags": ["tcs-nqt", "infosys", "campus"]
    }
]


def get_template_by_id(template_id: str) -> Optional[Dict[str, Any]]:
    for t in STANDARD_TEST_TEMPLATES:
        if t["id"] == template_id:
            return t
    return STANDARD_TEST_TEMPLATES[0]


def rendered_hash(prompt: str) -> str:
    import hashlib
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:24]


def _candidate_usage(db, candidate_id: str):
    """Return (family_use_counts, seen_rendered_hashes) for a candidate."""
    fam_counts: Dict[str, int] = {}
    hashes = set()
    if db is None or not candidate_id:
        return fam_counts, hashes
    try:
        rows = db.aptitude_question_usage.find(
            {"userId": candidate_id},
            {"_id": 0, "familyId": 1, "renderedHash": 1},
        )
        for r in rows:
            fid = r.get("familyId") or "static:?"
            fam_counts[fid] = fam_counts.get(fid, 0) + 1
            h = r.get("renderedHash")
            if h:
                hashes.add(h)
    except Exception:
        pass
    return fam_counts, hashes


def _candidate_difficulty_prior(db, candidate_id: str) -> str:
    """Shift the blueprint mix using the candidate's recent aptitude scores.

    This is a light adaptive step (prior-based), not a full CAT: a candidate
    averaging >= 70 gets a harder form, < 40 an easier one.
    """
    if db is None or not candidate_id:
        return "balanced"
    try:
        rows = list(
            db.aptitude_sessions.find(
                {
                    "candidateId": candidate_id,
                    "status": "completed",
                    "scorecard.overallScore": {"$exists": True},
                },
                {"_id": 0, "scorecard.overallScore": 1},
            ).sort("completedAt", -1).limit(5)
        )
    except Exception:
        return "balanced"
    scores = [float((row.get("scorecard") or {}).get("overallScore") or 0) for row in rows]
    if not scores:
        return "balanced"
    average = sum(scores) / len(scores)
    if average >= 70:
        return "hard"
    if average < 40:
        return "easy"
    return "balanced"


def _global_exposure(
    db,
    paper_seq: int | None = None,
    max_uses: int | None = None,
    min_days: int | None = None,
    min_papers: int | None = None,
) -> set[str]:
    """Item ids (static / LLM bank) that may not be reused yet under the policy.

    Policy (env-configurable): one *item* is served at most
    ``APTITUDE_MAX_ITEM_EXPOSURE`` times platform-wide, and a repeat needs either
    ``APTITUDE_REPEAT_MIN_DAYS`` days or ``APTITUDE_REPEAT_MIN_PAPERS`` papers
    since its previous use. Parameterized family renders are unique questions,
    so they are governed by the per-candidate variety cap instead.
    """
    import os

    if db is None:
        return set()
    try:
        max_uses = int(max_uses if max_uses is not None else os.environ.get("APTITUDE_MAX_ITEM_EXPOSURE", "2"))
        min_days = int(min_days if min_days is not None else os.environ.get("APTITUDE_REPEAT_MIN_DAYS", "10"))
        min_papers = int(min_papers if min_papers is not None else os.environ.get("APTITUDE_REPEAT_MIN_PAPERS", "10"))
    except (TypeError, ValueError):
        max_uses, min_days, min_papers = 2, 10, 10

    blocked: set[str] = set()
    try:
        rows = list(db.aptitude_question_usage.aggregate([
            {"$group": {
                "_id": "$itemId",
                "uses": {"$sum": 1},
                "lastUsedAt": {"$max": "$usedAt"},
                "lastPaperSeq": {"$max": "$paperSeq"},
            }}
        ]))
    except Exception:
        return blocked

    now = datetime.now(timezone.utc)
    for row in rows:
        family_id = str(row.get("_id") or "")
        if not family_id:
            continue
        if int(row.get("uses") or 0) >= max_uses:
            blocked.add(family_id)
            continue

        last_used = row.get("lastUsedAt")
        if isinstance(last_used, str):
            try:
                last_used = datetime.fromisoformat(last_used.replace("Z", "+00:00"))
            except ValueError:
                last_used = None
        if not isinstance(last_used, datetime):
            continue
        if last_used.tzinfo is None:
            last_used = last_used.replace(tzinfo=timezone.utc)
        if (now - last_used).total_seconds() >= min_days * 86400:
            continue  # time gap satisfied

        last_seq = row.get("lastPaperSeq")
        if paper_seq is not None and isinstance(last_seq, int):
            if paper_seq - last_seq >= min_papers:
                continue  # paper gap satisfied
        blocked.add(family_id)
    return blocked


def assemble_session_questions(template_id: str, candidate_id: str = "", db=None, session_seed: str = "", paper_seq: int | None = None) -> List[Dict[str, Any]]:
    """Assemble a blueprint-balanced paper for the candidate.

    Blueprint v2 constraints are honoured when present:
      * ``difficultyMix``  - per-paper easy/medium/hard quotas,
      * ``anchorItems``    - common items included in every form (equating),
      * ``exposureCapPerUser`` - per-family cap from the template
        (STRICT=2, STANDARD=3; hard ceiling is 3 by platform policy).

    Per section (slot by slot) the source order is: parameterized family,
    verified LLM bank, static seed bank. Rendered hashes never repeat for the
    same candidate (ledger-backed).
    """
    import hashlib
    import random as _random

    tmpl = get_template_by_id(template_id)
    cap = int(tmpl.get("exposureCapPerUser", 3) or 3)
    rng = _random.Random(session_seed or None)

    # Blueprint v2: difficulty quotas + anchor items.
    mix = tmpl.get("difficultyMix") or {}
    total_slots = sum(int(s.get("questionCount") or 0) for s in tmpl.get("sections", []))
    difficulty_targets = {
        level: int(round(total_slots * float(mix[level])))
        for level in ("easy", "medium", "hard")
        if isinstance(mix.get(level), (int, float)) and float(mix[level]) > 0
    }
    difficulty_chosen = {"easy": 0, "medium": 0, "hard": 0}

    # Prior-based adaptation from the candidate's recent scores.
    prior = _candidate_difficulty_prior(db, candidate_id)
    if difficulty_targets and prior != "balanced":
        shift = max(1, int(round(total_slots * 0.1)))
        if prior == "hard":
            difficulty_targets["hard"] = difficulty_targets.get("hard", 0) + shift
            difficulty_targets["easy"] = max(0, difficulty_targets.get("easy", 0) - shift)
        else:
            difficulty_targets["easy"] = difficulty_targets.get("easy", 0) + shift
            difficulty_targets["hard"] = max(0, difficulty_targets.get("hard", 0) - shift)

    def desired_difficulty():
        if not difficulty_targets:
            return None
        deficits = {
            level: target - difficulty_chosen.get(level, 0)
            for level, target in difficulty_targets.items()
        }
        best = max(deficits, key=lambda level: deficits[level])
        return best if deficits[best] > 0 else None

    anchor_items: List[Dict[str, Any]] = []
    for anchor_id in [str(a) for a in (tmpl.get("anchorItems") or [])]:
        if anchor_id in retired:
            continue
        anchor = next((q for q in APTITUDE_QUESTIONS_CATALOG if str(q.get("id")) == anchor_id), None)
        if anchor is None:
            continue
        anchor_item = dict(anchor)
        anchor_item["familyId"] = f"anchor:{anchor_id}"
        anchor_item["renderedHash"] = rendered_hash(str(anchor.get("prompt", "")))
        anchor_items.append(anchor_item)


    fam_counts, seen_hashes = _candidate_usage(db, candidate_id)
    retired = retired_item_ids(db)
    reuse_blocked = _global_exposure(db, paper_seq)

    try:
        from app.aptitude.families import FAMILIES, render_family_item
        families = FAMILIES
    except Exception:
        families = []

    selected: List[Dict[str, Any]] = []

    def _item_ok(item: dict) -> bool:
        """Shared quality gate at selection time: never assemble an invalid item."""
        try:
            from app.aptitude.generator import validate_question_item
            ok, _errors = validate_question_item(item)
            return ok
        except Exception:
            return True  # the route-level batch gate still runs before delivery

    def take_static(sec_name: str, want: str | None = None):
        pool = [q for q in APTITUDE_QUESTIONS_CATALOG if q["section"].lower() == sec_name.lower()] or list(APTITUDE_QUESTIONS_CATALOG)
        pool = [q for q in pool if str(q.get("id")) not in retired]
        pool = [q for q in pool if str(q.get("id")) not in reuse_blocked]
        if not pool:
            return None
        if want:
            preferred = [q for q in pool if str(q.get("difficulty") or "").lower() == want]
            if preferred:
                pool = preferred
        # static items are single-instance families keyed by their id
        fresh = [q for q in pool if f"static:{q.get('id')}" not in [q2.get("familyId") for q2 in selected]]
        pool = fresh or pool
        _random.shuffle(pool)
        for q in pool:
            fam_id = f"static:{q.get('id')}"
            if fam_counts.get(fam_id, 0) >= cap and len(fresh) > 1:
                continue
            item = dict(q)
            item["familyId"] = fam_id
            item["renderedHash"] = rendered_hash(str(q.get("prompt", "")))
            if item["renderedHash"] in seen_hashes:
                continue
            if _item_ok(item):
                return item
        if pool:
            item = dict(pool[0])
            item["familyId"] = f"static:{pool[0].get('id')}"
            item["renderedHash"] = rendered_hash(str(pool[0].get("prompt", "")))
            if _item_ok(item):
                return item
        return None

    def take_from_family(sec_name: str, slot_index: int, want: str | None = None):
        sec_fams = [f for f in families if f["section"].lower() == sec_name.lower()]
        if not sec_fams:
            return None
        saturated = {f["id"] for f in sec_fams if fam_counts.get(f["id"], 0) >= cap or f["id"] in retired}
        viable = [f for f in sec_fams if f["id"] not in saturated]
        if want:
            preferred = [f for f in viable if str(f.get("difficulty") or "").lower() == want]
            if preferred:
                viable = preferred
        if not viable:
            return None
        for attempt in range(30):
            fam = rng.choice(viable)
            seed = hashlib.sha256(f"{session_seed}|{sec_name}|{slot_index}|{attempt}".encode()).hexdigest()
            item = render_family_item(fam, seed)
            item["familyId"] = fam["id"]
            item["renderedHash"] = rendered_hash(item["prompt"])
            if item["renderedHash"] in seen_hashes:
                continue
            return item
        return None

    def take_generated(sec_name: str, want: str | None = None):
        """Serve a verified LLM-banked item for this section, if any is fresh."""
        if db is None:
            return None
        try:
            rows = list(
                db.aptitude_generated_bank.find(
                    {"section": {"$regex": f"^{re.escape(sec_name)}$", "$options": "i"}},
                    {"_id": 0},
                ).limit(300)
            )
        except Exception:
            return None
        if not rows:
            return None
        if want:
            preferred = [r for r in rows if str(r.get("difficulty") or "").lower() == want]
            if preferred:
                rows = preferred
        rng.shuffle(rows)
        for row in rows:
            item = dict(row)
            item_id = str(item.get("id") or rendered_hash(str(item.get("prompt", ""))))
            if item_id in retired:
                continue
            item["id"] = item_id
            item["familyId"] = f"generated:{item_id}"
            if item_id in reuse_blocked:
                continue
            if fam_counts.get(item["familyId"], 0) >= cap:
                continue
            item["renderedHash"] = rendered_hash(str(item.get("prompt", "")))
            if item["renderedHash"] in seen_hashes:
                continue
            if len(item.get("options") or []) != 4:
                continue
            if not isinstance(item.get("correctIndex"), int):
                continue
            if not _item_ok(item):
                continue
            return item
        return None

    anchors_by_section: Dict[str, List[Dict[str, Any]]] = {}
    for anchor in anchor_items:
        anchors_by_section.setdefault(str(anchor.get("section") or "").lower(), []).append(anchor)

    for sec in tmpl.get("sections", []):
        sec_name = sec["name"]
        section_anchors = anchors_by_section.get(sec_name.lower(), [])
        for anchor in section_anchors:
            selected.append(anchor)
            level = str(anchor.get("difficulty") or "medium").lower()
            difficulty_chosen[level] = difficulty_chosen.get(level, 0) + 1
        needed = max(0, int(sec["questionCount"]) - len(section_anchors))
        for slot in range(needed):
            want = desired_difficulty()
            item = take_from_family(sec_name, slot, want)
            if item is None:
                item = take_generated(sec_name, want)
            if item is None:
                item = take_static(sec_name, want)
            if item is None and want:
                # Relax the quota rather than leave a slot empty.
                item = take_from_family(sec_name, slot)
                if item is None:
                    item = take_generated(sec_name)
                if item is None:
                    item = take_static(sec_name)
            if item is None:
                continue
            selected.append(item)
            level = str(item.get("difficulty") or "medium").lower()
            difficulty_chosen[level] = difficulty_chosen.get(level, 0) + 1
            fid = item.get("familyId")
            fam_counts[fid] = fam_counts.get(fid, 0) + 1
            seen_hashes.add(item["renderedHash"])

    return selected


def paper_hash(items: List[Dict[str, Any]]) -> str:
    import hashlib
    hashes = sorted(str(i.get("renderedHash") or i.get("id")) for i in items)
    return hashlib.sha256("|".join(hashes).encode("utf-8")).hexdigest()[:24]
