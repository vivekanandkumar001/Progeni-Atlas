"""
Progeni Atlas — Aptitude HTML Print-to-PDF Report Renderer
==========================================================
Extracted from `app.aptitude.routes` to keep route handlers concise.
"""
from __future__ import annotations

import html as html_lib
from datetime import datetime, timezone


def _esc(value) -> str:
    return html_lib.escape(str(value if value is not None else ""))


def render_aptitude_report_html(session_id: str, doc: dict, scorecard: dict) -> str:
    sc = scorecard
    safe_title = _esc(doc.get("templateTitle", "Aptitude Assessment"))
    cand_name = _esc(doc.get("candidateName", "Candidate"))
    cand_email = _esc(doc.get("candidateEmail", ""))
    overall = float(sc.get("overallScore") or 0)
    accuracy = float(sc.get("accuracyPercent") or 0)
    trust = int(sc.get("trustScore") or 0)
    verdict = str(sc.get("integrityVerdict") or "clean")
    percentile = sc.get("percentile")
    percentile_txt = f"{percentile}th percentile" if percentile is not None else "Benchmarking"
    cutoff = sc.get("cutoffScore")
    meets = sc.get("meetsCutoff")
    correct_n = int(sc.get("correct") or 0)
    incorrect_n = int(sc.get("incorrect") or 0)
    attempted_n = int(sc.get("attempted") or 0)
    total_n = int(sc.get("totalQuestions") or 0)
    penalty = float(sc.get("penaltyPoints") or 0)
    negative = bool(sc.get("negativeMarking") or penalty > 0)
    pace = str(sc.get("speedIndex") or "Balanced")
    avg_secs = sc.get("avgSecondsPerQuestion")
    pace_rushed = avg_secs is not None and float(avg_secs) < 25 and accuracy < 50
    pace_txt = "Rushed" if pace_rushed else pace
    telemetry = doc.get("telemetry") or {}
    duration_minutes = int(doc.get("durationMinutes") or 0)
    started = _esc(str(doc.get("startedAt") or "")[:16].replace("T", " "))
    completed = _esc(str(doc.get("completedAt") or "")[:16].replace("T", " "))
    now_str = datetime.now(timezone.utc).strftime("%b %d, %Y")

    quality = sc.get("dataQuality") or {}
    quality_notice = (
        '<div class="notice"><b>Data quality notice</b>'
        f'<div>{_esc(quality.get("notice"))}</div></div>'
    ) if quality else ""

    cutoff_chip = ""
    if cutoff is not None:
        cutoff_chip = (
            f'<span class="chip {"chip-pass" if meets else "chip-fail"}">'
            f'{"Above" if meets else "Below"} cut-off · {float(cutoff):.0f}%</span>'
        )
    penalty_line = (
        f'<div class="penalty">Penalized score: {correct_n} correct − {penalty} penalty '
        f'(0.25 × {incorrect_n} wrong answers)</div>'
    ) if negative else ""

    radar_rows = "".join(
        f"<tr><td>{_esc(r.get('pillar'))}</td>"
        f"<td class=\"num\">{float(r.get('score') or 0):.1f}%</td>"
        f"<td class=\"num\">{float(r.get('benchmark') or 0):.0f}%</td>"
        f"<td>{'Above' if float(r.get('score') or 0) >= float(r.get('benchmark') or 0) else 'Below'} benchmark</td></tr>"
        for r in (sc.get("radar") or [])
    )

    section_rows = ""
    for name, s in (sc.get("sectionBreakdown") or {}).items():
        attempted = int(s.get("attempted") or 0)
        sec_accuracy = round((int(s.get("correct") or 0) / attempted) * 100, 1) if attempted else 0.0
        section_rows += (
            f"<tr><td><b>{_esc(name)}</b></td>"
            f"<td class=\"num\">{attempted}/{int(s.get('total') or 0)}</td>"
            f"<td class=\"num\">{int(s.get('correct') or 0)}</td>"
            f"<td class=\"num\">{sec_accuracy}%</td>"
            f"<td><div class=\"bar\"><span style=\"width:{max(0, min(100, sec_accuracy))}%\"></span></div></td>"
            f"<td class=\"num\">{round(float(s.get('timeSpent') or 0), 1)}s</td></tr>"
        )

    review_blocks = []
    for idx, q in enumerate(sc.get("review") or [], start=1):
        options = q.get("options") or []
        correct_index = q.get("correctIndex")
        selected_index = q.get("selectedOptionIndex")
        options_html = ""
        for opt_idx, option in enumerate(options):
            classes = ["opt"]
            marks = []
            if opt_idx == correct_index:
                classes.append("opt-correct")
                marks.append("correct answer")
            if opt_idx == selected_index:
                if opt_idx != correct_index:
                    classes.append("opt-wrong")
                marks.append("your answer")
            options_html += (
                f'<div class="{" ".join(classes)}">'
                f'<span class="opt-letter">{chr(65 + opt_idx)}</span>'
                f'<span class="opt-text">{_esc(option)}</span>'
                f'<span class="opt-mark">{_esc(" · ".join(marks))}</span>'
                "</div>"
            )
        if q.get("isCorrect"):
            result, result_class = "Correct", "res-correct"
        elif q.get("isAttempted"):
            result, result_class = "Incorrect", "res-wrong"
        else:
            result, result_class = "Unanswered", "res-none"

        solutions = ""
        if q.get("shortSolution"):
            solutions += f'<div class="sol sol-short"><b>Short solution:</b> {_esc(q.get("shortSolution"))}</div>'
        detailed = q.get("detailedSolution") or q.get("explanation")
        if detailed:
            solutions += f'<div class="sol"><b>Detailed solution:</b> {_esc(detailed)}</div>'
        if q.get("formula"):
            solutions += f'<div class="sol sol-formula"><b>Formula:</b> {_esc(q.get("formula"))}</div>'

        review_blocks.append(
            f'<div class="q">'
            f'<div class="q-head">'
            f'<span class="q-num">Q{idx}</span>'
            f'<span class="q-meta">{_esc(q.get("section"))} · {_esc(q.get("topic"))} · {_esc(q.get("difficulty"))}</span>'
            f'<span class="q-time">{float(q.get("timeSpentSeconds") or 0):.0f}s</span>'
            f'<span class="q-res {result_class}">{result}</span>'
            f'</div>'
            f'<div class="q-prompt">{_esc(q.get("prompt"))}</div>'
            f'{options_html}{solutions}</div>'
        )
    review_html = "".join(review_blocks) or '<p class="muted">No question-level review available.</p>'

    telemetry_tiles = "".join(
        f'<div class="tile"><span>{label}</span><b>{int(telemetry.get(key) or 0)}</b></div>'
        for label, key in (
            ("Tab switches", "tabSwitchCount"),
            ("Fullscreen exits", "fullscreenExitCount"),
            ("DevTools", "devtoolsOpenedCount"),
            ("Copy / paste", "copyPasteAttempts"),
        )
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Progeni Atlas Aptitude Report - {safe_title}</title>
<style>
  :root {{ --ink:#0f172a; --muted:#64748b; --faint:#94a3b8; --line:#e2e8f0; --accent:#0284c7; --good:#059669; --bad:#e11d48; --warn:#d97706; }}
  @page {{ size: A4; margin: 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; color: var(--ink); background:#fff; margin:0; padding:24px; font-size:12px; line-height:1.45; }}
  .noprint {{ text-align:right; margin-bottom:12px }}
  .noprint button {{ padding:8px 16px; background:var(--accent); color:#fff; border:0; border-radius:8px; font-weight:700; cursor:pointer; font-size:12px }}
  .head {{ display:flex; justify-content:space-between; align-items:center; gap:16px; border-bottom:2px solid var(--accent); padding-bottom:12px; }}
  .logo {{ font-weight:800; font-size:20px; letter-spacing:-0.4px }}
  .sub {{ font-size:9px; color:var(--muted); text-transform:uppercase; letter-spacing:.12em; font-family:monospace }}
  .cand {{ text-align:right }}
  .cand-name {{ font-size:15px; font-weight:800; letter-spacing:-0.2px }}
  .cand-mail {{ font-size:10px; color:var(--muted); margin-top:1px }}
  .meta-row {{ display:flex; flex-wrap:wrap; gap:4px 18px; font-family:monospace; font-size:9px; color:var(--muted); margin-top:8px }}
  .meta-row b {{ color:var(--faint); font-weight:700; text-transform:uppercase; letter-spacing:.08em; margin-right:4px }}
  h1 {{ margin:0; font-size:20px; letter-spacing:-0.3px }}
  .who {{ margin:3px 0 0; color:var(--muted); font-size:12px }}
  .summary {{ display:flex; gap:14px; border:1px solid var(--line); border-radius:14px; padding:16px; margin:16px 0; }}
  .score-block {{ min-width:180px; border-right:1px solid var(--line); padding-right:16px }}
  .score {{ font-size:44px; font-weight:800; line-height:1; letter-spacing:-1.5px }}
  .score-label {{ font-size:9px; text-transform:uppercase; letter-spacing:.14em; color:var(--faint); margin-top:4px }}
  .chips {{ margin-top:8px; display:flex; flex-wrap:wrap; gap:6px }}
  .chip {{ display:inline-block; padding:2px 9px; border-radius:999px; border:1px solid var(--line); font-size:9px; font-weight:700; text-transform:uppercase; letter-spacing:.05em; }}
  .chip-pass {{ border-color:#a7f3d0; background:#ecfdf5; color:var(--good) }}
  .chip-fail {{ border-color:#fecdd3; background:#fff1f2; color:var(--bad) }}
  .chip-neutral {{ background:#f8fafc; color:var(--muted) }}
  .penalty {{ margin-top:8px; font-size:10px; color:var(--muted) }}
  .metrics {{ display:grid; grid-template-columns:repeat(3, 1fr); gap:10px; flex:1 }}
  .metric {{ border:1px solid var(--line); border-radius:10px; padding:10px }}
  .metric .k {{ font-size:9px; text-transform:uppercase; letter-spacing:.12em; color:var(--faint) }}
  .metric .v {{ font-size:18px; font-weight:800; margin-top:2px; font-variant-numeric:tabular-nums }}
  .metric .s {{ font-size:9px; color:var(--muted); margin-top:2px }}
  .good {{ color:var(--good) }} .bad {{ color:var(--bad) }} .warn {{ color:var(--warn) }}
  .notice {{ border:1px solid #fcd34d; background:#fffbeb; border-radius:10px; padding:10px 12px; margin:12px 0; font-size:10px }}
  h3 {{ font-size:10px; text-transform:uppercase; letter-spacing:.14em; color:var(--muted); margin:20px 0 6px; }}
  table {{ width:100%; border-collapse:collapse; font-size:10.5px }}
  th, td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top }}
  th {{ background:#f8fafc; text-transform:uppercase; font-size:8.5px; letter-spacing:.08em; color:var(--muted) }}
  .num {{ font-variant-numeric:tabular-nums; white-space:nowrap }}
  .bar {{ height:6px; background:#f1f5f9; border-radius:999px; overflow:hidden; min-width:80px }}
  .bar span {{ display:block; height:100%; background:var(--accent); border-radius:999px }}
  .muted {{ color:var(--faint) }}
  .q {{ border:1px solid var(--line); border-radius:12px; padding:12px; margin:10px 0; page-break-inside:avoid; }}
  .q-head {{ display:flex; flex-wrap:wrap; align-items:center; gap:8px; border-bottom:1px solid var(--line); padding-bottom:6px; }}
  .q-num {{ font-weight:800; font-size:10px; background:#f1f5f9; border-radius:5px; padding:1px 6px }}
  .q-meta {{ font-size:9.5px; color:var(--muted); flex:1 }}
  .q-time {{ font-size:9.5px; color:var(--faint); font-family:monospace }}
  .q-res {{ font-size:9px; font-weight:800; text-transform:uppercase; letter-spacing:.06em }}
  .res-correct {{ color:var(--good) }} .res-wrong {{ color:var(--bad) }} .res-none {{ color:var(--faint) }}
  .q-prompt {{ margin:8px 0; font-size:11px; white-space:pre-line }}
  .opt {{ display:flex; gap:8px; align-items:flex-start; border:1px solid var(--line); border-radius:8px; padding:5px 8px; margin:3px 0; font-size:10px }}
  .opt-letter {{ font-weight:800; color:var(--faint); min-width:14px }}
  .opt-text {{ flex:1 }}
  .opt-mark {{ font-size:8.5px; text-transform:uppercase; letter-spacing:.05em; white-space:nowrap; color:var(--muted) }}
  .opt-correct {{ border-color:#a7f3d0; background:#ecfdf5 }}
  .opt-correct .opt-mark {{ color:var(--good); font-weight:700 }}
  .opt-wrong {{ border-color:#fecdd3; background:#fff1f2 }}
  .opt-wrong .opt-mark {{ color:var(--bad); font-weight:700 }}
  .sol {{ margin-top:6px; font-size:10px; color:var(--muted); background:#f8fafc; border-radius:8px; padding:7px 9px }}
  .sol b {{ color:var(--ink) }}
  .sol-short {{ background:#ecfdf5 }}
  .sol-formula {{ background:#eff6ff; font-family:monospace }}
  .tiles {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:8px }}
  .tile {{ border:1px solid var(--line); border-radius:8px; padding:8px }}
  .tile span {{ display:block; font-size:8.5px; text-transform:uppercase; letter-spacing:.1em; color:var(--faint) }}
  .tile b {{ font-size:14px; font-variant-numeric:tabular-nums }}
  .foot {{ border-top:1px solid var(--line); margin-top:26px; padding-top:10px; font-size:9px; color:var(--faint); display:flex; justify-content:space-between; gap:12px }}
  @media print {{ body {{ padding:0 }} .noprint {{ display:none }} .q {{ break-inside:avoid }} }}
</style></head><body>
<div class="noprint"><button onclick="window.print()">Print / Save as PDF</button></div>
<div class="head">
  <div><div class="logo">PROGENI ATLAS</div><div class="sub">Aptitude &amp; Cognitive Screening</div></div>
  <div class="cand"><div class="cand-name">{cand_name}</div>{f'<div class="cand-mail">{cand_email}</div>' if cand_email else ''}</div>
</div>
<div class="meta-row">
  <span><b>Ref</b>{session_id.upper()}</span><span><b>Issued</b>{now_str}</span><span><b>Started</b>{started}</span><span><b>Completed</b>{completed}</span>
</div>
<div style="margin-top:14px"><h1>{safe_title}</h1><p class="who">{total_n} items · {duration_minutes} minutes · single overall timer</p></div>
<div class="summary">
  <div class="score-block">
    <div class="score">{overall:.1f}%</div>
    <div class="score-label">Overall score</div>
    <div class="chips"><span class="chip chip-neutral">{correct_n}/{total_n} correct</span>{cutoff_chip}<span class="chip chip-neutral">Integrity: {verdict}</span></div>
    {penalty_line}
  </div>
  <div class="metrics">
    <div class="metric"><div class="k">Percentile</div><div class="v">{percentile_txt}</div><div class="s">norm pool {sc.get('normPoolSize', 0)}</div></div>
    <div class="metric"><div class="k">Accuracy</div><div class="v">{accuracy:.1f}%</div><div class="s">{correct_n} of {attempted_n} attempted</div></div>
    <div class="metric"><div class="k">Pace</div><div class="v {('bad' if pace_rushed else '')}">{pace_txt}</div><div class="s">{f'{float(avg_secs):.1f}s / question' if avg_secs is not None else 'response cadence'}</div></div>
    <div class="metric"><div class="k">Integrity trust</div><div class="v {('good' if verdict == 'clean' else 'warn' if verdict == 'review' else 'bad')}">{trust}/100</div><div class="s">{'Clean session' if verdict == 'clean' else 'Review recommended' if verdict == 'review' else 'Flagged for review'}</div></div>
    <div class="metric"><div class="k">Unanswered</div><div class="v">{int(sc.get('unanswered') or 0)}</div><div class="s">of {total_n} items</div></div>
    <div class="metric"><div class="k">Benchmark</div><div class="v">{float(sc.get('benchmarkScore') or 60):.0f}%</div><div class="s">platform reference line</div></div>
  </div>
</div>
{quality_notice}
<h3>Section breakdown</h3>
<table><thead><tr><th>Section</th><th>Attempted</th><th>Correct</th><th>Accuracy</th><th>Distribution</th><th>Time</th></tr></thead>
<tbody>{section_rows or '<tr><td colspan="6" class="muted">No section data</td></tr>'}</tbody></table>
<h3>Cognitive profile vs benchmark</h3>
<table><thead><tr><th>Pillar</th><th>Score</th><th>Benchmark</th><th>Status</th></tr></thead>
<tbody>{radar_rows or '<tr><td colspan="4" class="muted">No pillar data</td></tr>'}</tbody></table>
<h3>Integrity &amp; proctoring</h3>
<div class="tiles">{telemetry_tiles}</div>
<h3>Question review ({len(sc.get('review') or [])} items)</h3>
{review_html}
<div class="foot"><span>Progeni Atlas · Verified screening dossier</span><span>Candidate-authorized copy · Generated {now_str} · Tamper-evident ledger</span></div>
</body></html>"""
