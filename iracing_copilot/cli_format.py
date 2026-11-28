"""Shared formatting for a Diagnosis - a full text block (terminal/overlay)
and a short spoken version (text-to-speech), used across all the demo
scripts so they stay in sync.
"""


def format_diagnosis(result):
    lines = [f"radio: {result.radio_message}", "", result.symptom_summary]
    for ev in result.cited_evidence:
        lines.append(f"  evidence - {ev.source}: {ev.observation}")
    for rec in result.recommendations:
        path = " > ".join(rec.setup_path)
        lines.append(
            f"  -> {path}: {rec.current_value} -> {rec.recommended_value} "
            f"[{rec.confidence}] - {rec.reasoning}"
        )
    for fb in result.driving_feedback:
        lines.append(f"  driving tip - {fb.observation}: {fb.suggestion}")
    if not result.recommendations and not result.driving_feedback:
        lines.append("  no confident recommendation")
    for caveat in result.caveats:
        lines.append(f"  caveat: {caveat}")
    return "\n".join(lines)


def print_diagnosis(result):
    print("\n" + format_diagnosis(result))


def speakable_diagnosis(result):
    """The one-line, radio-call-style message to speak aloud - see
    Diagnosis.radio_message for how it's generated. The full breakdown
    (evidence, every recommendation/tip, caveats) only goes to
    format_diagnosis() - a human race engineer wouldn't read a written
    report over the radio either."""
    return result.radio_message
