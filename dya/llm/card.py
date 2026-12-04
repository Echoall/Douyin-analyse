import json
from pathlib import Path

from dya.llm.client import LLMError, OverBudget
from dya.models import Card


HOOKS = (
    "反常识", "提问", "痛点直击", "结果前置", "身份代入", "数字清单", "冲突对比", "情绪共鸣", "其他"
)
PROMPT = Path(__file__).with_name("prompts").joinpath("card_v1.md").read_text()


def validate_card(raw, basis):
    data = json.loads(raw)
    keys = Card.__dataclass_fields__
    if not isinstance(data, dict) or data.keys() != keys.keys():
        raise ValueError("card keys")
    if type(data["relevance"]) is not int or not 0 <= data["relevance"] <= 3:
        raise ValueError("card relevance")
    if data["hook_type"] not in HOOKS or data["basis"] != basis:
        raise ValueError("card category")
    for name, maximum in {"headline": 30, "angle": 30, "pain_point": 40}.items():
        value = data[name]
        if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum:
            raise ValueError(name)
    for name, (minimum, maximum, length) in {
        "why_viral": (0, 3, 40), "beats": (3, 3, 200), "takeaways": (1, 2, 200), "risk": (0, 10, 200)
    }.items():
        values = data[name]
        if not isinstance(values, list) or not minimum <= len(values) <= maximum:
            raise ValueError(name)
        if any(not isinstance(value, str) or not 0 < len(value.strip()) <= length for value in values):
            raise ValueError(name)
    return Card(**data)


def generate_card(llm, video, profile):
    basis = "text" if video.text else "title_only"
    material = json.dumps({
        "account_profile": profile, "title": video.title, "text": video.text[:3000],
        "likes": video.likes, "comments": video.comments, "shares": video.shares,
        "collects": video.collects,
    }, ensure_ascii=False)
    for attempt in range(2):
        try:
            raw = llm.complete(PROMPT, material)
        except OverBudget:
            return None, "over_budget", None
        except LLMError as error:
            return None, "failed", str(error)
        try:
            card = validate_card(raw, basis)
            return card, "ok" if basis == "text" else "title_only", None
        except (ValueError, TypeError):
            if attempt:
                return None, "failed", "CARD_SCHEMA_INVALID"
    raise AssertionError("card retry exhausted")
