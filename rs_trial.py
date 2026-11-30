"""Present the three-chapter RS manuscript in the trial reader."""


from matcher import KEYS, transformed
from rs_gpt import ADVICE_TITLES


def format_trial(report):
    first, second, third = report["chapters"]
    *body, story = second["paragraphs"]
    example = {**story, "heading": "작품 속 닮은 커플", "emphasize_lead": False, "couple": True}
    sections = [{"title": title, "paragraphs": []} for title in ADVICE_TITLES]
    by_title = {section["title"]: section for section in sections}
    section = sections[0]
    for p in third["paragraphs"]:
        section = by_title.get(p["heading"], section)
        section["paragraphs"].append({**p, "heading": None})
    return {"chapters": [
        first,
        {**second, "paragraphs": [*body, example]},
        {"title": "두 사람을 위한 조언", "sections": sections},
    ]}


def trial_match(vector, ranked):
    """Use the existing romance ranking and retain its score breakdown."""
    normalized = transformed(vector)
    candidates = [
        {"id": ident, "distance": distance,
         "axis_distance": {key: ((normalized[key] - entry["story_vector"][key]) / 25) ** 2
                           for key in KEYS}}
        for distance, ident, entry in ranked if ident.startswith("c")
    ]
    winner = next(entry for _, ident, entry in ranked if ident == candidates[0]["id"])
    return winner, {
        "rule": "minimum_romance_distance_then_id",
        "selected_id": winner["id"],
        "normalized_vector": normalized,
        "margin": candidates[1]["distance"] - candidates[0]["distance"],
        "candidates": candidates,
    }
