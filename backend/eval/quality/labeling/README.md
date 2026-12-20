# Independent labeling

**Do not open `../mapping_PRIVATE.csv`.** It maps the neutral ids back to
the original corpus and would bias you.

1. Open only your own sheet (`labeler_A.csv` or `labeler_B.csv`).
2. Write your labels into your own `labeler_X_labels.csv`, keyed by `turn_id`.
3. `decision`: PASS | PROBE_FURTHER | SWITCH_TOPIC | CLARIFY.
4. `relevance_0_10`, `depth_0_10`, `correctness_0_10`: integers 0-10.
5. `confidence_1_5`: how sure you are (5 = very sure).
6. Work independently - do not discuss with the other labeler.
7. After both are done: `python eval/quality/compute_agreement.py`
