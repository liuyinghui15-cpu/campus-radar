"""Conservative, deterministic matching and relationship-candidate helpers."""
from __future__ import annotations

import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MATCH_STATES = {"free", "conflict", "unknown"}
ELIGIBILITY_STATES = {"eligible", "ineligible", "unknown"}
CHANGE_TYPES = {"duplicate", "supplement", "update", "cancellation", "unknown"}
_CHANGE_WORDS = re.compile(r"(?:改期|更正|变更|取消|延期|补充|更新|通知|原定|调整)")


def _timezone(context: dict[str, Any]) -> ZoneInfo:
    name = context.get("timezone") or "Asia/Shanghai"
    try:
        return ZoneInfo(name)
    except (TypeError, ZoneInfoNotFoundError):
        return ZoneInfo("Asia/Shanghai")


def _instant(value: Any, timezone: ZoneInfo) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if result.tzinfo is None or result.utcoffset() is None:
        return None
    return result.astimezone(timezone)


def _overlap(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


def _time_analysis(item: dict[str, Any], context: dict[str, Any], timezone: ZoneInfo) -> tuple[str, list[str]]:
    reasons: list[str] = []
    start = _instant(item.get("start_at"), timezone)
    end = _instant(item.get("end_at"), timezone)
    if start is None or end is None or end <= start:
        reasons.append("事项缺少有效的明确开始/结束区间，时间冲突未知")
        return "unknown", reasons

    entries = context.get("schedule_entries")
    if not isinstance(entries, list):
        reasons.append("未提供可验证的课表覆盖，不能判定无冲突")
        return "unknown", reasons

    definite_conflict = False
    possible_conflict = False
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            possible_conflict = True
            reasons.append(f"课表候选[{index}]格式无效，覆盖不完整")
            continue
        if item.get("id") is not None and entry.get("item_id") == item.get("id"):
            # The event's own accepted schedule row is not a conflict with itself.
            continue
        status = entry.get("status")
        if not isinstance(status, str):
            possible_conflict = True
            reasons.append(f"课表候选[{index}]状态类型无效，按信息不完整处理")
            continue
        if status == "cancelled":
            continue
        if status not in {"confirmed", "tentative"}:
            possible_conflict = True
            reasons.append(f"课表候选[{index}]状态未知，按信息不完整处理")
            continue
        other_start = _instant(entry.get("start_at"), timezone)
        other_end = _instant(entry.get("end_at"), timezone)
        if other_start is None or other_end is None or other_end <= other_start:
            possible_conflict = True
            reasons.append("存在时间不完整的课表记录，无法排除冲突")
            continue
        if _overlap(start, end, other_start, other_end):
            if status == "confirmed":
                definite_conflict = True
                reasons.append(f"与已确认安排重叠：{entry.get('title') or '未命名安排'}")
            else:
                possible_conflict = True
                reasons.append(f"与暂定安排可能重叠：{entry.get('title') or '未命名安排'}")

    coverage_complete = context.get("schedule_coverage_complete") is True
    if definite_conflict:
        return "conflict", reasons
    if possible_conflict:
        reasons.append("课表中存在未知或暂定覆盖，不能断言无冲突")
        return "unknown", reasons
    if not coverage_complete:
        reasons.append("没有明确声明课表覆盖完整，不能断言无冲突")
        return "unknown", reasons
    reasons.append("在已声明完整的课表覆盖中未发现重叠")
    return "free", reasons


def _eligibility_analysis(item: dict[str, Any], context: dict[str, Any]) -> tuple[str, list[str]]:
    requirement = item.get("eligibility_text")
    if not isinstance(requirement, str) or not requirement.strip():
        return "unknown", ["来源未提供明确资格条件，资格状态未知"]
    preferences = context.get("preferences")
    background = preferences.get("background_text") if isinstance(preferences, dict) else None
    # Free-form background text is not enough to establish a match/non-match safely.
    if not isinstance(background, str) or not background.strip():
        return "unknown", ["未提供用户资格背景，不能判定已符合或不符合"]
    return "unknown", ["资格条件与自由文本背景不能安全地自动等同，需用户确认"]


def analyze_item(item: dict, context: dict) -> dict:
    """Return match_info without inferring unknown schedule or eligibility facts.

    `free` requires a valid item interval and an explicitly complete schedule
    coverage. Confirmed overlaps are conflict even if other coverage is unknown.
    User commute buffer is deliberately not treated as route travel time.
    """
    if not isinstance(item, dict):
        raise TypeError("item must be a dict")
    if not isinstance(context, dict):
        raise TypeError("context must be a dict")
    timezone = _timezone(context)
    time_conflict, time_reasons = _time_analysis(item, context, timezone)
    eligibility_status, eligibility_reasons = _eligibility_analysis(item, context)
    reasons = time_reasons + eligibility_reasons
    buffer = context.get("preferences", {}).get("commute_buffer_minutes") if isinstance(context.get("preferences"), dict) else None
    if isinstance(buffer, (int, float)) and not isinstance(buffer, bool) and buffer > 0:
        reasons.append("用户自设通勤缓冲不代表真实路线耗时，未据此推断可达性")
    return {
        "time_conflict": time_conflict,
        "eligibility_status": eligibility_status,
        "reasons": reasons,
    }


def _normalized_title(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"^\s*\[[^\]]+\]\s*", "", value).casefold()
    text = _CHANGE_WORDS.sub("", text)
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def suggest_item_links(draft: dict, candidates: list[dict]) -> dict:
    """Suggest only supplied candidate IDs; never mutate or claim a confirmed link.

    An explicit related ID in draft change_info is honored only if present in
    candidates. Otherwise, a unique exact normalized title match can be proposed
    for review. Similarity alone does not create a relation.
    """
    if not isinstance(draft, dict):
        raise TypeError("draft must be a dict")
    if not isinstance(candidates, list):
        raise TypeError("candidates must be a list")

    valid_candidates = [candidate for candidate in candidates if isinstance(candidate, dict) and isinstance(candidate.get("id"), str) and candidate["id"]]
    candidate_ids = {candidate["id"] for candidate in valid_candidates}
    change_info = draft.get("change_info")
    requested_type = change_info.get("change_type") if isinstance(change_info, dict) else None
    if not isinstance(requested_type, str) or requested_type not in CHANGE_TYPES or requested_type == "unknown":
        title = draft.get("title", "")
        if isinstance(title, str) and re.search(r"取消|撤销", title):
            requested_type = "cancellation"
        elif isinstance(title, str) and re.search(r"改期|更正|变更|延期|调整|更新", title):
            requested_type = "update"
        elif isinstance(title, str) and re.search(r"补充", title):
            requested_type = "supplement"
        else:
            requested_type = "unknown"

    explicit_ids = []
    supplied_unknown_ids = False
    if isinstance(change_info, dict):
        related = change_info.get("related_item_ids")
        if isinstance(related, list):
            explicit_ids = [value for value in related if isinstance(value, str) and value in candidate_ids]
            supplied_unknown_ids = bool(related) and not explicit_ids

    matches: list[dict[str, Any]] = []
    exact_title_match = False
    if explicit_ids:
        matches = [candidate for candidate in valid_candidates if candidate["id"] in set(explicit_ids)]
    elif not supplied_unknown_ids:
        draft_title = _normalized_title(draft.get("title"))
        if draft_title:
            exact = [candidate for candidate in valid_candidates if _normalized_title(candidate.get("title")) == draft_title]
            exact_title_match = len(exact) == 1
            matches = exact if exact_title_match else []

    ids = list(dict.fromkeys(candidate["id"] for candidate in matches))
    if ids and requested_type == "unknown" and exact_title_match:
        requested_type = "duplicate"
    reasons: list[str] = []
    if not valid_candidates:
        reasons.append("没有提供可引用的候选事项，未猜测系统 ID")
    elif len(ids) == 1:
        reasons.append("仅提出一个已有候选关联，需人工核对来源与版本；不自动修改已确认日程")
    elif len(ids) > 1:
        # Defensive: explicit IDs can contain multiple candidates; keep the ambiguity visible.
        reasons.append("存在多个候选关联，需人工选择；不自动修改已确认日程")
    elif requested_type != "unknown":
        reasons.append("变更类型已识别，但未找到唯一可靠候选关联")
    else:
        reasons.append("未识别明确更正/取消关系，未自动关联")

    # Keep fuzzy similarity diagnostic-only; it must never promote an ID.
    if not ids and valid_candidates:
        draft_key = _normalized_title(draft.get("title"))
        if draft_key:
            best = max((SequenceMatcher(None, draft_key, _normalized_title(c.get("title"))).ratio() for c in valid_candidates), default=0.0)
            if best >= 0.6:
                reasons.append("存在相似标题但并非精确唯一匹配，仅作复核提示")

    review_status = "needs_review" if requested_type != "unknown" or ids else draft.get("review_status", "needs_review")
    if review_status not in {"ready", "needs_review"}:
        review_status = "needs_review"
    return {
        "related_item_ids": ids,
        "change_type": requested_type if requested_type in CHANGE_TYPES else "unknown",
        "reasons": reasons,
        "review_status": review_status,
    }


__all__ = ["analyze_item", "suggest_item_links"]
