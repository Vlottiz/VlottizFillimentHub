"""Read a calibration print from a photo: which labelled block/pattern looks best.

Only for tests whose answer is a label printed on the part (temperature tower, flow
tests, the PA pattern). Height-based tests need calipers, not a photo.

The AI is asked for the label of the best part *and* every label it can read. The
answer is only offered if it's a sensible value for that test and one of the labels
it actually read, so a guess that isn't on the print is dropped. It's a suggestion:
it fills the box, and you check it before saving.
"""

from __future__ import annotations

import base64
import json
import re

from . import calibration

# test -> (input key to fill, allowed range, step the labels come in, extra hint for the AI)
READABLE = {
    "temperature": ("best_temp", 150, 350, 5,
                    "Labels are temperatures in °C (e.g. 230, 225, 220 ...), one per block."),
    "flow_pass1": ("modifier", -20, 20, 5,
                   "Labels are -20, -15, -10, -5, 0, 5, 10, 15, 20 printed on top of each square."),
    "flow_pass2": ("modifier", -9, 0, 1, "Labels are 0, -1, -2 ... -9 printed on top of each square."),
    "flow_yolo": ("modifier", -0.05, 0.05, 0.005,
                  "Labels are small decimals like -0.05, -0.04 ... 0.05 printed on or next to each block."),
    "pressure_advance": ("pa", 0.0, 0.2, 0.001,
                         "This is the PA PATTERN test: rows of nested V shapes with PA values printed above them. "
                         "If only every other V is labelled, the unlabelled one is halfway between its neighbours."),
}

SYSTEM = (
    "You look at a photo of a 3D-printing calibration print and pick the best part, using the rules given.\n"
    "Rules:\n"
    "- Read the numbers printed on the part. Only report numbers you can actually see in the photo.\n"
    "- If the labels are unreadable, or the parts look the same, set best to null and say so.\n"
    "- Be honest about certainty: high only if the difference is clear in the photo."
)


def schema() -> dict:
    return {"type": "object", "properties": {
        "labels_seen": {"type": "array", "items": {"type": "number"}},
        "best": {"type": ["number", "null"]},
        "reason": {"type": "string"},
        "certainty": {"type": "string", "enum": ["high", "medium", "low"]},
    }, "required": ["labels_seen", "best", "reason", "certainty"]}


def prompt(test: str) -> str:
    t = calibration.TESTS[test]
    key, lo, hi, step, hint = READABLE[test]
    return (f"Test: {t['title']}.\nWhat the print is: {t['what_you_get']}\n{hint}\n"
            "How to judge which part is best:\n- " + "\n- ".join(t["measure"]) +
            f"\n\nReport every label you can read (labels_seen), the label of the best part (best), "
            f"one or two sentences on why (reason), and how certain you are.")


def _on_grid(v: float, lo: float, step: float) -> bool:
    n = (v - lo) / step
    return abs(n - round(n)) < 1e-6 or step < 0.01  # fine labels (PA, YOLO) can be read between marks


def read(chat, test: str, images: list[bytes]) -> dict:
    if test not in READABLE:
        raise ValueError("This test is read with calipers, not from a photo")
    if not images:
        raise ValueError("Add a photo of the print first")
    key, lo, hi, step, _ = READABLE[test]
    msg = {"role": "user", "content": prompt(test), "images": [base64.b64encode(b).decode() for b in images[:3]]}
    content = chat([{"role": "system", "content": SYSTEM}, msg], schema())
    try:
        raw = json.loads(content)
    except ValueError:
        m = re.search(r"\{.*\}", content or "", re.S)
        raw = json.loads(m.group(0)) if m else {}
    seen = [float(x) for x in raw.get("labels_seen") or [] if isinstance(x, (int, float))]
    best = raw.get("best")
    certainty = raw.get("certainty") if raw.get("certainty") in ("high", "medium", "low") else "low"
    reason = str(raw.get("reason") or "").strip()[:400]
    problem = None
    if not isinstance(best, (int, float)):
        problem = "The AI couldn't pick one from this photo."
    elif not lo <= best <= hi or not _on_grid(float(best), lo, step):
        problem = f"The AI read {best:g}, which isn't a label this test prints."
    elif seen and not any(abs(best - s) < 1e-9 for s in seen) and test != "pressure_advance":
        problem = f"The AI picked {best:g}, but that isn't one of the labels it read ({', '.join(f'{s:g}' for s in seen)})."
    if problem:
        return {"input": key, "value": None, "reason": reason, "certainty": "low", "labels_seen": seen,
                "problem": problem + " Try a sharper photo, straight on, in good light, or judge it yourself."}
    value = int(best) if float(best).is_integer() and step >= 1 else round(float(best), 4)
    return {"input": key, "value": value, "reason": reason, "certainty": certainty, "labels_seen": seen,
            "problem": None}
