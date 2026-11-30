"""Compose the provider-free manuscript from confirmed chart placements."""

import re

from compatibility_v11 import CTRL, GEN, STEM_ELEMENTS
from rs_gpt import BRANCH_NAMES, CHART_SYMBOLS, STEM_NAMES, check_advice, check_trial_focus, trial_focus, validate
from rs_synthesis import with_particle


SEATS = {
    "year": ("연간", "연지"),
    "month": ("월간", "월지"),
    "day": ("일간", "일지"),
    "hour": ("시간", "시지"),
}
PERIODS = {"year": "해", "month": "달", "day": "날", "hour": "시각"}
SEASON_PHASE = dict(zip("寅卯辰巳午未申酉戌亥子丑", ("첫 달", "가운데 달", "마지막 달") * 4))

# Each role describes a relationship theme, with room for either response.
ROLE_LENSES = {
    "비견": "동등하게 선택하는 감각",
    "겁재": "맡은 일을 스스로 이끄는 힘",
    "식신": "돌봄과 꾸준한 표현",
    "상관": "표현과 기존 방식에 대한 질문",
    "편재": "막힌 계획에도 새 선택지를 찾는 태도",
    "정재": "맡은 몫을 꾸준히 지키는 태도",
    "편관": "급할 때 우선순위와 책임을 분명히 하는 태도",
    "정관": "둘이 정한 약속을 지키는 태도",
    "편인": "생각을 혼자 정리할 여유",
    "정인": "마음을 알아주는 관계",
}

# Concrete cues can be observed without assuming the couple has had the experience.
ROLE_CUES = {
    "비견": "자기 의견을 먼저 묻고 각자 고를 몫을 남겨 줄 때",
    "겁재": "한 번 맡은 일은 자기 방식으로 끝낼 수 있도록 맡겨 줄 때",
    "식신": "지난번에 힘들다고 한 일을 기억하고 먼저 손을 보태 줄 때",
    "상관": "다른 의견을 내도 왜 그렇게 생각하는지 끝까지 들어 줄 때",
    "편재": "하던 방법이 막혔을 때 당장 시도할 만한 대안을 같이 찾을 때",
    "정재": "눈에 띄지 않는 일도 부탁할 때마다 처음부터 설명할 필요가 없을 때",
    "편관": "급한 일이 생겼을 때 누가 무엇부터 맡을지 분명하게 짚어 줄 때",
    "정관": "서로 확인한 기준을 한 사람만의 판단으로 바꾸지 않을 때",
    "편인": "말을 고르는 동안 결론을 재촉하지 않고 기다려 줄 때",
    "정인": "해결책을 꺼내기 전에 무슨 일이 있었는지 먼저 물어 줄 때",
}

MONTH_SCENES = {
    "비견": "함께 쓰는 공간을 정리하다 물건을 어디에 둘지 의견이 갈릴 때",
    "겁재": "손님이 오기 전 두 사람이 한꺼번에 같은 일에 손을 댈 때",
    "식신": "한 사람이 지친 얼굴로 돌아왔을 때",
    "상관": "늘 한 사람이 먼저 안부를 묻게 된 이야기를 꺼낼 때",
    "편재": "함께 고른 선물이 품절됐을 때",
    "정재": "매일 하던 집안일을 한 사람이 며칠 맡기 어려울 때",
    "편관": "급한 연락을 받고 두 사람이 동시에 움직여야 할 때",
    "정관": "공동 지출에서 어디까지 상의할지 처음 정할 때",
    "편인": "서운하다는 이야기를 예상치 못하게 들었을 때",
    "정인": "평소보다 답이 늦게 와서 그동안 무슨 일이 있었는지 묻게 될 때",
}

MONTH_WINDOWS = {
    "비견": "각자 생각을 정리하고 한 가지 의견을 들고 올 수 있는 때",
    "겁재": "둘 다 진행 중인 일을 내려놓고 담당을 의논할 수 있는 때",
    "식신": "도움이 필요한 사람이 원하는 것까지 말할 기운이 남아 있는 때",
    "상관": "서운함이 막 올라온 순간을 지나 질문을 끝까지 들을 수 있는 때",
    "편재": "선택지 두어 개를 실제 여건과 견주어 볼 여유가 있는 때",
    "정재": "평소 누가 어떤 일을 맡고 있는지 한눈에 확인할 수 있는 때",
    "편관": "당장 수습할 일을 마치고 우선순위를 함께 돌아볼 수 있는 때",
    "정관": "이미 정한 기준을 써 본 뒤 불편했던 점을 기억할 수 있는 때",
    "편인": "혼자 생각할 시간을 가진 뒤 답할 준비가 된 때",
    "정인": "중간에 자리를 뜰 걱정 없이 상대 사정을 끝까지 들을 수 있는 때",
}

ROLE_QUESTIONS = {
    "비견": "각자 결정하고 싶은 일과 같이 결정하고 싶은 일은 어디서 나뉘나요?",
    "겁재": "서로 먼저 정하고 싶은 일이 겹칠 때 결정권을 어떻게 나누면 편한가요?",
    "식신": "어떤 말이나 행동이 반복될 때 챙김을 받고 있다고 느끼나요?",
    "상관": "다른 의견을 들을 때 무엇부터 알아주면 이야기를 계속하기 편한가요?",
    "편재": "선택지가 늘었을 때 어떤 변화까지 함께 검토하고 싶나요?",
    "정재": "서로 꾸준히 맡아 주길 바라는 몫은 무엇인가요?",
    "편관": "분명한 기준이 든든하게 느껴질 때와 부담스러울 때는 어떻게 다른가요?",
    "정관": "서로 지켜야 한다고 여기는 약속의 범위는 어디까지인가요?",
    "편인": "생각을 혼자 정리하는 동안 상대가 어떻게 기다려 주면 편한가요?",
    "정인": "무엇을 먼저 들어 주면 이해받았다고 느끼나요?",
}

# The label carries the meaning even when color is unavailable.
ROLE_TOOLS = {
    "비견": "함께 쓸 물건을 고를 때 같은 색의 견본을 한 장씩 들어 보세요. 각자 집은 견본을 보고 무엇이 마음에 들었는지 먼저 들으면 두 사람 의견이 모두 선택에 들어와요.",
    "겁재": "둘이 짐을 꾸릴 때 직접 챙기겠다고 한 가방에 같은 색 끈을 달아 보세요. 맡은 짐은 스스로 마무리할 수 있게 상대에게 넘겨줘요.",
    "식신": "상대가 고마웠다고 한 돌봄이 있다면 그때 쓴 컵이나 식기를 다음에 다시 꺼내 보세요. 같은 돌봄을 받고 싶은지 곁에서 물으면 취향이 달라졌을 때도 알아차릴 수 있어요.",
    "상관": "함께 쓰는 책이나 지도에서 고쳐 보고 싶은 곳에 붙였다 뗄 수 있는 표시를 써 보세요. 상대가 표시한 곳도 보면서 서로 다른 이유를 먼저 들을 수 있어요.",
    "편재": "좋았던 대안이 생기면 견본이나 사진 두 개를 옆에 두고 나란히 살펴보세요. 머릿속으로만 비교할 때 놓치기 쉬운 차이를 두 사람이 직접 볼 수 있어요.",
    "정재": "서로 챙겨 주기로 한 소모품을 같은 바구니에 두고 남은 양을 함께 살펴보세요. 받는 사람은 아직 필요한지 알리고, 챙기는 사람은 계속 맡을 수 있는 만큼만 채워요.",
    "편관": "급히 챙길 물건을 눈에 띄는 주머니 한 곳에 모아 보세요. 급한 일이 끝나면 그중 무엇부터 꺼냈을 때 둘 다 움직이기 쉬웠는지 돌아봐요.",
    "정관": "함께 쓰는 물건의 원래 자리에 같은 색 받침을 두어 보세요. 둘이 한번 정한 기준을 같은 방식으로 지키는 일이 얼마나 편한지 볼 수 있어요.",
    "편인": "대화가 벅찰 때 잠시 쉬자는 뜻으로 찻잔을 옆으로 옮겨 보세요. 상대는 말을 덧붙이기 전에 기다리고, 쉬자고 한 사람이 준비되면 잔을 되돌려 대화를 열어요.",
    "정인": "이야기를 듣는 동안 휴대전화를 뒤집어 놓아 보세요. 말하는 사람이 끝났다고 할 때 들은 내용 중 마음에 남은 한 가지를 짚어 주세요.",
}
MONTH_EXPECTATIONS = {
    "비견": "각자 판단을 내리고 나서 의견을 모으는 방식",
    "겁재": "할 일을 먼저 나누고 각자 진행하는 방식",
    "식신": "말보다 손에 잡히는 도움부터 건네는 방식",
    "상관": "정해진 방식도 이유가 있으면 바로 다시 의논하는 방식",
    "편재": "여러 선택지를 놓고 상황에 맞게 바꾸는 방식",
    "정재": "이미 맡은 몫과 순서를 먼저 지키는 방식",
    "편관": "우선순위와 마감부터 분명히 하는 방식",
    "정관": "정해 둔 약속을 먼저 기준으로 삼는 방식",
    "편인": "한번 생각을 정리한 뒤 의견을 꺼내는 방식",
    "정인": "상대 사정을 먼저 듣고 다음 일을 정하는 방식",
}


# Each action makes the monthly reading observable in a joint decision.
MONTH_ACTIONS = {
    "비견": "각자의 안을 먼저 말해 보세요",
    "겁재": "각자 맡고 싶은 일을 하나씩 골라 보세요",
    "식신": "당장 건넬 수 있는 도움 하나를 제안해 보세요",
    "상관": "바꾸고 싶은 조건과 그 이유를 하나씩 말해 보세요",
    "편재": "막힌 안을 대신할 후보를 하나 내 보세요",
    "정재": "바뀌어도 계속 맡을 일을 먼저 밝혀 보세요",
    "편관": "지금 결정해야 하는 일과 미뤄도 되는 일을 나눠 보세요",
    "정관": "이번에도 지키고 싶은 약속을 하나 말해 보세요",
    "편인": "생각을 정리한 뒤 언제 답할 수 있는지 알려 주세요",
    "정인": "상대 사정을 먼저 듣고 바꿔 줄 수 있는 조건을 말해 보세요",
}

DAY_RESPONSES = {
    "비견": "함께 결정할 몫을 남겨 주세요",
    "겁재": "직접 맡아 보고 싶은 범위를 밝혀 주세요",
    "식신": "다음에도 받고 싶은 구체적인 배려를 말해 주세요",
    "상관": "그 제안에서 다시 의논하고 싶은 점을 짚어 주세요",
    "편재": "남겨 두고 싶은 대안 하나와 그 이유를 말해 주세요",
    "정재": "꾸준히 이어갈 수 있는 몫을 골라 주세요",
    "편관": "급할 때도 바꾸기 어려운 기준을 먼저 알려 주세요",
    "정관": "바뀌어도 둘이 지킬 약속을 확인해 주세요",
    "편인": "생각할 시간을 얼마나 두고 다시 얘기할지 말해 주세요",
    "정인": "상대가 먼저 들어 주면 좋을 사정을 한 가지 말해 주세요",
}


def day_month_view(ref, facts, charts):
    day, month = sorted(facts[ref]["sources"], key=lambda source: source["pillar"])
    owner, other = day["person"], month["person"]
    palace_ref = f"{owner}.palace"
    month_ref = charts[other]["month_command"]["principal_id"]
    return owner, other, palace_ref, month_ref


TRINE_ELEMENTS = {"申子辰": "수", "亥卯未": "목", "寅午戌": "화", "巳酉丑": "금"}
STORY_LINKS = {
    "c01": "광한루에서 생긴 호감은 두 사람에게 같은 출발점이지만, 이후 이별을 건너는 동안에는 서로의 마음을 무엇으로 확인할지가 중요해져요",
    "c02": "오작교가 두 사람이 보고 싶다는 마음을 실제 만남으로 옮길 수 있게 해 주듯, 배려도 전할 여건이 마련될 때 상대에게 닿아요",
    "c03": "평강은 기반을 마련해 주고 온달은 스스로 익히며, 두 사람이 저마다 할 수 있는 몫을 맡아요",
    "c06": "서호에서 빌려준 우산은 다음 만남을 만들었지만, 정체가 알려진 뒤에는 허선에게 백소정이 어떤 사정에 놓여 있는지 이해하는 일이 남아요",
    "c10": "무도회에서 처음 상대를 볼 때는 집안의 이름을 몰랐기에, 서로가 누구인지 알게 된 뒤에는 가까워지고 싶은 마음을 어떻게 행동에 옮길지 새로 정해야 해요",
    "c11": "다아시의 편지는 엘리자베스가 첫 판단을 다시 검토할 이유를 주고, 이후의 행동은 편지에서 들은 말을 믿을 수 있는지 판단할 새 근거가 돼요",
    "c13": "오랜 시간이 흐른 뒤 서로를 확인하는 장면은 상대에 대한 인상과 관계에서 확인하고 싶은 조건을 구분해 볼 만한 대목이에요",
    "c18": "한쪽이 준비한 재회는 내가 관계에 들인 노력과 상대가 기대한 만남이 어떻게 다를 수 있는지 보여 줘요",
    "f01": "같은 사건에 서로 다른 방식으로 관여하는 장면은 두 사람이 상대의 기여를 어떤 기준에서 읽는지 돌아보게 해요",
    "f02": "같은 상황에 대한 판단이 다른 장면은 두 사람이 같은 관계를 서로 다른 기준에서 읽는다는 점과 연결돼요",
    "f03": "한 사람이 상대의 능력을 알아보는 장면은 내가 상대의 무엇에 의미를 두는지 돌아볼 만한 대목이에요",
    "f04": "첫 만남과 이후 관계가 달라지는 장면은 상대에게 받은 인상과 가까워진 뒤 형성된 기대를 구분해 보게 해요",
}

STORY_EVENTS = {
    "c01": "두 사람은 광한루에서 처음 만나 정을 맺어요",
    "c02": "칠석에 견우와 직녀가 오작교에서 만났다는 이야기가 전해져요",
    "c03": "평강은 온달이 무예와 생활의 기반을 갖추도록 도와요",
    "c06": "백소정의 정체가 드러나며 허선과의 관계가 흔들려요",
    "c10": "로미오와 줄리엣은 무도회에서 처음 만나요",
    "c11": "청혼과 편지, 위컴 사건을 거치면서 엘리자베스와 다아시는 서로에 대한 판단을 바꿔요",
    "c13": "귀향한 오디세우스와 페넬로페는 서로를 확인해요",
    "c18": "개츠비는 부를 쌓아 데이지와 다시 만나려 해요",
    "f01": "홈즈가 사건을 풀어 가는 동안 왓슨은 동행하며 기록을 남겨요",
    "f02": "산초는 돈키호테의 판단을 자신이 보는 현실에 비추어 받아들여요",
    "f03": "포숙아가 관중의 능력을 인정해 추천했다는 고사가 전해져요",
    "f04": "처음에는 맞서 싸운 길가메시와 엔키두가 이후 친구가 되어 함께 모험해요",
}


def paragraph(refs, *sentences, heading=None, lead=False):
    return {"heading": heading, "emphasize_lead": lead,
            "text": " ".join(sentences), "evidence_ids": list(dict.fromkeys(refs))}


def as_role(role):
    return with_particle(role, "으로", "로")


def glyph(symbol):
    return f"{(STEM_NAMES | BRANCH_NAMES)[symbol]}({symbol})"


def element_relation(source, master):
    if source == master:
        return "같은 계열"
    if GEN[source] == master:
        return "힘을 보태는 쪽"
    if GEN[master] == source:
        return "힘이 흘러나가는 쪽"
    if CTRL[source] == master:
        return "힘을 제어하는 쪽"
    return "힘을 써서 다루는 쪽"


def seasonal_effect(principal, master):
    source, day = (CHART_SYMBOLS[s] for s in (principal, master))
    center = with_particle(glyph(principal), "은", "는")
    if source["element"] == day["element"]:
        same_as = with_particle(glyph(master), "과", "와")
        return f"이 달의 중심인 {center} {same_as} 같은 {day['element_name']} 기운이에요."
    source_name = with_particle(source["element_name"], "이", "가")
    day_name = with_particle(day["element_name"], "이", "가")
    effect = element_relation(source["element"], day["element"])
    if GEN[source["element"]] == day["element"]:
        target = with_particle(day["element_name"], "을", "를")
        return f"이 달의 중심인 {center} {source['element_name']}에 해당해, {source_name} {target} 돕는 관계로 봐요."
    if GEN[day["element"]] == source["element"]:
        return f"이 달의 중심인 {center} {source['element_name']}에 해당해, 일간 쪽의 {day_name} 이 기운을 돕는 방향으로 읽어요."
    return f"이 달의 중심인 {center} {glyph(master)}에 대해 {effect}이에요."


def natal(owner, chart, facts, name):
    master = chart["day_master"]
    element = chart["element"]
    month = chart["month_command"]
    day_ref = f"{owner}.day.stem"
    coverage = f"{owner}.coverage"
    placements = {ref: f for ref, f in facts.items() if f.get("person") == owner}
    roots = [(ref, f) for ref, f in placements.items() if f.get("layer") == "hidden"
             and STEM_ELEMENTS[f["symbol"]] == element]
    roots.sort(key=lambda item: (item[1]["symbol"] != master, item[1]["tier"] != "본기"))
    root_places = [
        f"{PERIODS[fact['pillar']]} 자리 {glyph(fact['branch'])} 속 {glyph(fact['symbol'])}"
        for _, fact in roots[:2]
    ]
    root_text = (
        f"{', '.join(root_places)}처럼 아랫글자 속 글자(지장간)에서 기준 글자와 같은 오행을 찾으면 ‘뿌리가 있다’고 해요."
        if roots else "확정된 아랫글자 안에 배정된 글자(지장간)에서는 기준 글자와 오행이 같은 뿌리를 찾을 수 없어요."
    )
    start = f"{name}님의 태어난 날 윗글자는 {glyph(master)}이고, 다른 글자를 읽는 기준인 일간이에요."
    month_refs = []
    if month:
        month_refs.append(month["principal_id"])
        principal = facts[month["principal_id"]]["symbol"]
        phase = SEASON_PHASE[month["branch"]]
        month_label = with_particle(glyph(month["branch"]), "으로", "로")
        season = f"태어난 달의 아랫글자(월지)는 {month_label}, 절기로 나눈 달력에서 {month['season']}의 {phase}예요."
        backdrop = seasonal_effect(principal, master)
    else:
        season = "절기 경계에서 월 기둥이 확정되지 않아 계절의 지지는 보류했어요."
        backdrop = None
    first = paragraph([day_ref, coverage, *month_refs, *(ref for ref, _ in roots[:2])],
                      start, season, *([backdrop] if backdrop else []), root_text,
                      heading=f"{name}님의 계절과 뿌리", lead=owner == "a")

    groups = {}
    for ref, fact in placements.items():
        if fact.get("layer") == "stem" and ref != day_ref:
            effect = element_relation(STEM_ELEMENTS[fact["symbol"]], element)
            groups.setdefault(effect, []).append((ref, fact))
    surface = []
    for effect, group in groups.items():
        symbols = dict.fromkeys(f["symbol"] for _, f in group)
        labels = [f"두 자리에 있는 {glyph(symbol)}" if sum(f["symbol"] == symbol for _, f in group) == 2
                  else glyph(symbol) for symbol in symbols]
        surface.append(f"{', '.join(labels)}의 기운은 {effect}")
    surface_text = (
        "일간을 기준으로 윗글자들을 보면 " + "이고, ".join(surface) + "이에요."
        if len(surface) > 1 else
        "위에 드러난 글자에서 " + surface[0] + "이에요." if surface else
        "다른 윗글자들의 작용은 확정된 범위에서만 살필 수 있어요."
    )
    exposed = next(((ref, f, sref) for ref, f in placements.items()
                    if f.get("tier") and f["pillar"] in ("month", "day")
                    for group in groups.values() for sref, stem in group
                    if stem["symbol"] == f["symbol"]), None)
    extra_refs = []
    if exposed:
        href, hidden, sref = exposed
        extra_refs.extend([href, sref])
        link = f"{SEATS[hidden['pillar']][1]} {glyph(hidden['branch'])} 속 {glyph(hidden['symbol'])}도 천간, 곧 윗줄에서 같은 글자로 보여요."
    else:
        link = "달이나 날의 지지 속 글자가 일간 이외의 윗글자에 그대로 드러난 경우는 확인되지 않아요."
    if "hour" in chart["unresolved"]:
        limit = f"출생 시각을 확인할 수 없어 {name}님의 시주는 확인되지 않았어요. 전체 강약 판단도 보류해요."
    elif not month:
        limit = "계절의 영향이 확정돼야 뿌리의 힘도 가늠할 수 있어, 전체 강약은 보류해요."
    else:
        supportive_month = GEN[STEM_ELEMENTS[principal]] == element or STEM_ELEMENTS[principal] == element
        if roots and supportive_month:
            drains = any(effect != "같은 계열" and effect != "힘을 보태는 쪽" for effect in groups)
            limit = (
                "계절과 뿌리에서 일간을 돕는 근거를 찾을 수 있지만 윗줄에는 그 힘을 쓰거나 제한하는 글자도 있어 전체 강약은 보류해요."
                if drains else
                "달의 중심과 뿌리에 더해 윗글자에서도 보탬이 보여요. 힘을 얻는 근거가 여럿 있지만 전체 강약은 확정하기 어려워요."
            )
        elif roots:
            limit = "뿌리는 있지만 계절의 중심은 직접 힘을 보태는 관계가 아니어서, 뿌리의 유무만으로 강하다고 보기 어려워요."
        elif supportive_month:
            limit = "계절의 중심은 힘을 보태지만 지지에서 같은 계열의 뿌리가 확인되지 않아, 계절만으로 강하다고 보기 어려워요."
        else:
            limit = "계절의 중심과 뿌리에서는 직접 힘을 받는 근거가 제한적이에요. 윗글자의 도움까지 고려해야 하므로 약하다고 단정하지 않았어요."
    return [first, paragraph([day_ref, coverage, *month_refs, *extra_refs,
                              *(ref for group in groups.values() for ref, _ in group)],
                             surface_text, link, limit)]


def direction(viewer, other, names, facts):
    own, target = names[viewer], names[other]
    cross_ref = f"pair.{viewer}.reads.{other}"
    palace_ref = f"{viewer}.palace"
    read_ref = f"{viewer}.reads.{other}.palace"
    partner_ref = f"{viewer}.partner"
    cross, palace, read = (facts[ref] for ref in (cross_ref, palace_ref, read_ref))
    role, need, close_role = cross["ten_god"], palace["ten_god"], read["ten_god"]
    perceived = ROLE_LENSES[role]
    refs = [cross_ref, palace_ref, read_ref, "pair.palaces", f"{other}.palace", facts[palace_ref]["source_ids"][0]]
    own_master, other_master = (glyph(facts[ref]["symbol"]) for ref in cross["source_ids"])
    basis = f"{own}님에게 {target}님의 태어난 날 윗글자 {with_particle(other_master, '은', '는')} {as_role(role)} 읽혀요."
    if viewer == "a":
        basis += f" 이때 기준은 {own_master}이고, 기준 글자와 다른 글자의 관계를 나눈 이름이 십성이에요."
    else:
        basis += f" 이때 기준은 {with_particle(own_master, '이에요', '예요')}."
    own_seat = f"{own}님의 가까운 관계를 보는 날의 아랫글자(배우자궁)는 {glyph(palace['branch'])}이고, 그 안의 대표 글자 {with_particle(glyph(palace['principal_stem']), '은', '는')} {as_role(need)} 읽혀요."
    intro = f"처음에는 {with_particle(perceived, '이', '가')} 눈에 들어올 수 있고, 가까워진 뒤에는 {ROLE_CUES[need]} 마음이 놓이는지도 살펴볼 만해요."
    other_seat = f"{own}님에게 {target}님의 배우자궁 대표 글자 {with_particle(glyph(read['principal_stem']), '은', '는')} {with_particle(close_role, '이에요', '예요')}."
    encounter = (
        f"첫인상에서 읽은 {with_particle(perceived, '을', '를')} 가까운 사이에서도 느끼는지, {ROLE_CUES[close_role]} 살펴볼 수 있어요."
        if close_role == role else
        f"첫인상에서는 {with_particle(perceived, '이', '가')} 보였다면, 가까이 지낼 때는 {ROLE_CUES[close_role]} 상대의 배려로 받아들이는지도 살펴볼 만해요."
    )
    notes = []
    if partner := facts.get(partner_ref):
        refs.append(partner_ref)
        category = partner["category"]
        status = "들어요" if partner["cross_is_partner_star"] else "들지 않아요"
        notes.append(f"{own}님이 전통적으로 짝을 살피는 계열(배우자성)은 {category}이고, {target}님의 {with_particle(other_master, '은', '는')} 이 계열에 {status}.")
    if palace["matches_other_day_master"]:
        notes.append(f"{target}님의 {with_particle(other_master, '은', '는')} {own}님의 관계 자리 대표 글자와도 같아서, 상대에게서 처음 읽은 주제가 가까운 사이에서 바라는 반응과 이어지는지 살펴볼 수 있어요.")
    return [paragraph(refs, basis, own_seat, intro),
            paragraph(refs, other_seat, encounter, *notes)]


STRUCTURE = {
    "육합": ("공유하기 쉬운 기준", "두 지지가 짝을 이루므로 각자가 중요하게 여기는 것 중 맞닿는 부분이 있는지 살펴봐요."),
    "육충": ("따로 확인할 기준", "두 지지가 마주 보는 배치라 두 자리에서 읽은 기준이 어떤 조건에서 함께 성립할지 살펴봐요."),
    "상형": ("되짚을 기준", "두 자리를 나란히 놓을 때 생기는 형은 가까운 관계에서 기대 차이가 되풀이되는지 살필 단서예요."),
    "삼형": ("함께 봐야 할 세 자리", "세 글자를 함께 놓을 때 성립하므로, 여러 자리에서 읽은 기대가 한 관계 안에서 동시에 걸리는지를 살펴봐요."),
    "자형": ("되풀이되는 기준", "같은 글자가 두 자리에서 반복되므로, 비슷하다고 여긴 기준을 각자 어떻게 쓰는지 살펴봐요."),
    "육해": ("간접적으로 어긋날 수 있는 기준", "두 지지가 간접적으로 어긋나는 조합이라 각자 당연하게 여긴 전제를 확인할 단서로 읽어요."),
    "삼합": ("한 방향으로 모이는 세 자리", ""),
}

ELEMENT_PRACTICE = {
    "같은 계열": "{receiver}님과 {source}님이 의견을 하나씩 내고, 둘 다 받아들인 기준 하나만 같이 써 보세요.",
    "힘을 보태는 쪽": "{source}님은 무엇을 도울 수 있는지 말하고, {receiver}님이 어떤 도움을 받을지 고르게 해 보세요.",
    "힘이 흘러나가는 쪽": "{receiver}님이 어디까지 맡을 수 있는지 먼저 말하고, {source}님은 다음 단계 하나를 이어받아 보세요.",
    "힘을 제어하는 쪽": "{source}님이 지켜야 할 조건을 하나 제시하고, 그 범위 안에서 어떻게 할지는 {receiver}님이 골라 보세요.",
    "힘을 써서 다루는 쪽": "{receiver}님이 조정할 항목을 하나 맡고, {source}님이 직접 결정할 범위도 함께 정해 보세요.",
}
ELEMENT_COLORS = {"wood": "초록", "fire": "붉은색", "earth": "황토색", "metal": "흰색", "water": "검은색"}


def structure_paragraph(ref, charts, facts, names):
    fact = facts[ref]
    kind, sources = fact["kind"], fact["sources"]
    refs = [ref]
    title, meaning = STRUCTURE[kind]
    ordered_sources = sorted(sources, key=lambda source: (source["pillar"], source["symbol"]))
    seats = [f"{names[s['person']]}님이 태어난 {PERIODS[s['pillar']]} 아랫글자 {glyph(s['symbol'])}"
             for s in ordered_sources]
    placement = f"{', '.join(seats)} 사이에서 {with_particle(kind, '이', '가')} 성립해요."
    pillars = {s["pillar"] for s in sources}
    if pillars == {"day"}:
        title = "두 사람의 가까운 관계가 만나는 자리"
    perspectives = []
    for s in ordered_sources:
        owner = s["person"]
        if s["pillar"] == "day":
            key = f"{owner}.palace"
            role = facts[key]["ten_god"]
            perspectives.append(f"{names[owner]}님은 가까운 사이에서 {with_particle(ROLE_LENSES[role], '을', '를')} 중요하게 여기는지 살펴볼 수 있어요({role}).")
            refs.extend([key, facts[key]["source_ids"][0]])
        if s["pillar"] == "month":
            key = charts[owner]["month_command"]["principal_id"]
            role = facts[key]["ten_god"]
            perspectives.append(f"{names[owner]}님 쪽에서는 {MONTH_EXPECTATIONS[role]}이 자연스러운지 살펴봐요({role}).")
            refs.append(key)
    related = []
    related_refs = [ref]
    if kind in {"육충", "상형"}:
        physical = {(s["person"], s["pillar"]) for s in sources}
        for key, card in facts.items():
            if card.get("kind") != "삼형":
                continue
            triple = {(s["person"], s["pillar"]) for s in card["sources"]}
            if physical < triple:
                extra = next(s for s in card["sources"] if (s["person"], s["pillar"]) not in physical)
                extra_owner = extra["person"]
                triple_label = "축미술 삼형" if {s["symbol"] for s in card["sources"]} == set("丑未戌") else "삼형"
                related.append(f"앞의 두 자리에 {names[extra_owner]}님의 {SEATS[extra['pillar']][1]} {glyph(extra['symbol'])}까지 놓으면 {triple_label}이 돼요.")
                if extra["pillar"] == "month":
                    month_ref = charts[extra_owner]["month_command"]["principal_id"]
                    role = facts[month_ref]["ten_god"]
                    refs.append(month_ref)
                    related.append(f"이 달 자리의 대표 글자는 {as_role(role)} 읽혀, {names[extra_owner]}님에게는 {MONTH_EXPECTATIONS[role]}도 중요할 수 있어요.")
                    if {s["symbol"] for s in card["sources"]} == set("丑未戌") and role == "정재":
                        related.append(f"안부를 누가 먼저 묻느냐를 바꾸더라도, {names[extra_owner]}님이 원래 연락을 챙길 수 없는 시간이 있다면 그 몫까지 넘겨받는 제안은 부담이 될 수 있어요." if any(facts[r].get("ten_god") == "상관" for r in refs) else "새 방법을 의논할 때 이미 맡아 온 일 중 이어갈 몫을 먼저 구분하면, 바꾸고 싶은 부분만 따로 다룰 수 있어요.")
                    else:
                        related.append("앞에서 읽은 두 기대에 평소의 기준이 더해져요. 바꿀 행동을 고를 때 이 자리에서 읽은 기준도 지킬 수 있는지 살펴봐요.")
                else:
                    related.append("앞의 두 자리가 들어 있는 조합이에요. 새로운 다툼을 하나 더 세기보다, 같은 상황에서 함께 고려할 자리가 늘어나는 것으로 읽어요.")
                related_refs.append(key)
                break
    if kind in {"삼합", "삼형"}:
        symbols = {s["symbol"] for s in sources}
        for owner in names:
            existing = next((key for key, card in facts.items() if key.startswith(f"{owner}.")
                             and card.get("kind") == kind
                             and {s["symbol"] for s in card["sources"]} == symbols), None)
            if existing:
                related.append(f"{names[owner]}님의 원국에도 같은 조합이 있어요. 두 명식을 포갰을 때도 반복되는 구조예요.")
                related_refs.append(existing)
    if kind == "삼합":
        flow = next(
            element for group, element in TRINE_ELEMENTS.items() if set(group) == {s["symbol"] for s in sources})
        meaning = f"세 지지가 전통적으로 {flow}의 방향을 가리키며, 실제 기운의 변화 여부는 계절과 다른 자리의 조건까지 함께 살펴야 해요."
    if len(perspectives) == 2 and {s["pillar"] for s in sources} == {"day", "month"} and kind in {"육합", "육충"}:
        owner, other, palace_ref, month_ref = day_month_view(ref, facts, charts)
        need, habit = facts[palace_ref]["ten_god"], facts[month_ref]["ten_god"]
        sender, receiver = names[other], names[owner]
        scene = MONTH_SCENES[habit]
        symbols = frozenset(source["symbol"] for source in sources)
        combination = {
            frozenset("辰戌"): "진술충", frozenset("子丑"): "자축합",
            frozenset("丑未"): "축미충", frozenset("辰酉"): "진유합",
        }.get(symbols)
        if combination:
            placement = placement[:-1] + f"({combination})."
        month_core = glyph(facts[month_ref]["symbol"])
        day_core = glyph(facts[palace_ref]["principal_stem"])
        placement += f" 달 자리의 {with_particle(month_core, '은', '는')} {as_role(habit)}, 날 자리의 {with_particle(day_core, '은', '는')} {as_role(need)} 읽혀요."
        daily = f"{scene}, {sender}님은 {MONTH_EXPECTATIONS[habit]}에 익숙할 수 있고 {receiver}님은 {ROLE_CUES[need]} 마음이 놓일 수 있어요."
        bridge = (
            f"이 합은 {sender}님이 익숙한 방식으로 건넨 행동에 {receiver}님이 반기는 반응도 담길 수 있는 접점이에요."
            if kind == "육합" else
            f"이 충은 {sender}님이 익숙한 방식으로 이야기를 시작해도 {receiver}님이 필요로 하는 반응은 빠질 수 있음을 살피는 자리예요."
        )
        examples = {
            ("편인", "식신", "육충"): f"{sender}님에게는 저녁을 차리고 곧바로 무슨 일인지 묻는 것이 한 가지 돌봄일 수 있지만, {receiver}님에게는 저녁이 반가워도 바로 대답해야 한다면 부담이 되니, 저녁은 받고 이야기는 준비됐을 때 시작할 수 있어요.",
            ("비견", "식신", "육충"): f"{sender}님은 지친 상대 대신 저녁 메뉴까지 고르고 싶을 수 있고, {receiver}님은 무엇을 먹을지는 직접 고를 때 그 도움을 더 반갑게 받을 수 있어요.",
            ("정관", "정인", "육합"): f"{sender}님이 답장이 늦은 이유를 묻는 것은 상대 사정을 이해하는 출발점이고, {receiver}님은 그 설명을 듣고 둘 다 늦을 때 짧게 알려 주기로 정하면 배려가 이어진다고 느낄 수 있어요.",
            ("식신", "편인", "육합"): f"{sender}님이 생각을 정리하는 동안 잠시 대화를 쉬더라도 상대가 혼자 수습해야 할 일에 먼저 손을 보태면, {receiver}님에게는 그 기다림에도 돌봄이 이어지는 셈이에요.",
            ("편재", "상관", "육충"): f"{sender}님에게 안부를 먼저 묻게 된 일을 말하는 건 둘의 습관을 바꾸자는 제안일 수 있고, {receiver}님에게는 쉬는 날 먼저 안부를 묻는 식으로 시험해 볼 방법이 있어야 대화에 참여할 여지가 생겨요.",
        }
        bridge = examples.get((need, habit, kind), bridge)
        return [paragraph(refs, placement, daily, bridge, heading=title)] + (
            [paragraph([*related_refs, *refs], *related)] if related else []
        )
    if pillars == {"day"} and kind == "육합":
        if {s["symbol"] for s in sources} == set("辰酉"):
            placement = placement[:-1] + "(진유합)."
        first, second = (names[s["person"]] for s in ordered_sources)
        first_cue, second_cue = (ROLE_CUES[facts[f"{s['person']}.palace"]["ten_god"]] for s in ordered_sources)
        if first_cue == second_cue:
            meaning = f"두 사람 모두 {first_cue} 마음을 알아보기 쉬울 수 있어요. 각자가 그 기준을 실제로는 어떤 행동으로 받아들이는지 들어 보세요."
        else:
            meaning = f"{first}님은 {first_cue}, {second}님은 {second_cue} 마음을 알아보기 쉬울 수 있어요."
        joint = "두 자리가 모두 가까운 사이의 기대를 보는 자리라, 두 반응이 한 번의 만남에 함께 들어갈 때 합의 접점을 확인할 수 있어요."
        return [paragraph(refs, placement, meaning, joint, heading=title)]
    opening = (meaning, *perspectives, placement) if meaning else (*perspectives, placement)
    if len(opening) == 1:
        opening = (*opening, "이 조합은 해당하는 자리들을 함께 읽는 근거예요.")
    paragraphs = ([paragraph(refs, *opening[:2], heading=title), paragraph(refs, *opening[2:])]
                  if len(opening) > 4 else [paragraph(refs, *opening, heading=title)])
    if related:
        paragraphs.append(paragraph(related_refs, *related))
    return paragraphs


def compose_report(payload, couple):
    charts, facts = payload["charts"], payload["facts"]
    focus = trial_focus(facts)
    names = {"a": "ⓐ", "b": "ⓑ"}
    first = [p for owner, name in names.items() for p in natal(owner, charts[owner], facts, name)]
    structural = [group["ids"][0] for group in focus if group["kind"] != "perspectives"]
    pair = [p for ref in structural for p in structure_paragraph(ref, charts, facts, names)]
    readings = [p for owner, other in (("a", "b"), ("b", "a"))
                for p in direction(owner, other, names, facts)]
    readings[0]["heading"] = "서로에게서 보는 모습과 가까워질 때의 기대"
    pair.extend(readings)
    palace_roles = [facts[f"{owner}.palace"]["ten_god"] for owner in names]
    if not structural:
        comparison = (
            "두 사람이 가까운 사이에서 중요하게 여기는 주제는 같아요. 그 기대가 실제로 어떤 행동을 뜻하는지 각자의 말로 들어 보세요."
            if palace_roles[0] == palace_roles[1] else
            "두 사람이 가까운 사이에서 중요하게 여기는 주제는 서로 달라요. 한쪽에 반가운 반응이 상대에게도 필요한지는 각자의 말로 확인해 보세요."
        )
        pair.append(paragraph(["pair.palaces", "a.palace", "b.palace"], comparison))
    pair[0]["emphasize_lead"] = True

    directions = {day_month_view(ref, facts, charts)[0]: ref for ref in structural
                  if facts[ref]["kind"] in {"육합", "육충"}
                  and {s["pillar"] for s in facts[ref]["sources"]} == {"day", "month"}}
    paired_role = facts["a.palace"]["ten_god"] == facts["b.palace"]["ten_god"]
    review_first = min(names, key=lambda owner: (
        tuple(value or "" for value in charts[owner]["pillars"].values()), payload["names"][owner]
    ))
    keys, harmony, seasonal = [], [], []
    practice_refs = {}
    key_refs, element_refs, season_refs = [], [], []
    roles = {}
    for owner, other in (("a", "b"), ("b", "a")):
        name = names[owner]
        palace_ref = f"{owner}.palace"
        cross_ref = f"pair.{owner}.reads.{other}"
        roles[owner] = role = facts[palace_ref]["ten_god"]
        keys.append(f"{name}님, {ROLE_QUESTIONS[role]}")
        key_refs.append(palace_ref)
        read_ref = f"{owner}.reads.{other}.palace"
        if owner in directions:
            key_refs.append(directions[owner])
        if paired_role:
            if owner in directions and (other not in directions or owner == review_first):
                keys[-1] = f"{name}님, 상대가 먼저 의견을 냈을 때 그 이야기를 더 들어 보고 싶어지는 조건은 무엇인가요?"
            elif other in directions:
                keys[-1] = f"{name}님, 불편한 점을 먼저 꺼낼 때 함께 해 볼 방법까지 어떻게 제안하고 싶나요?"
                key_refs.append(directions[other])
            elif owner == review_first:
                keys[-1] = f"{name}님, 상대에게 기대하는 ‘{ROLE_LENSES[role]}’을 일상에서 어떤 행동으로 알아볼 수 있나요?"
            else:
                close_role = facts[read_ref]["ten_god"]
                keys[-1] = f"{name}님, 상대에게서 ‘{ROLE_LENSES[close_role]}’이 드러날 때 어떤 반응을 먼저 건네고 싶나요?"
                key_refs.append(read_ref)

        # Read the element relationship from each receiver’s day master.
        source, receiver = charts[other]["element"], charts[owner]["element"]
        effect = element_relation(source, receiver)
        source_label = CHART_SYMBOLS[charts[other]["day_master"]]["element_name"]
        receiver_label = CHART_SYMBOLS[charts[owner]["day_master"]]["element_name"]
        harmony.append(
            f"{name}님의 {receiver_label} 기운을 기준으로, {names[other]}님의 {source_label} 기운은 {with_particle(effect, '이에요', '예요')}. "
            f"{ELEMENT_PRACTICE[effect].format(receiver=name, source=names[other])}"
        )
        practice_refs[owner] = [cross_ref, palace_ref]
        if ref := directions.get(owner):
            _, _, _, month_ref = day_month_view(ref, facts, charts)
            habit = facts[month_ref]["ten_god"]
            harmony[-1] = (
                harmony[-1].split(". ", 1)[0] + ". "
                + f"{MONTH_SCENES[habit]}, {names[other]}님은 {MONTH_ACTIONS[habit]}. 이어서 {name}님은 {DAY_RESPONSES[role]}."
            )
            practice_refs[owner].extend([ref, palace_ref, month_ref])
        else:
            harmony[-1] += f" 그다음 {name}님은 {DAY_RESPONSES[role]}."
        element_refs.append(cross_ref)

        month = charts[owner]["month_command"]
        if month:
            month_ref = month["principal_id"]
            month_role = facts[month_ref]["ten_god"]
            seasonal.append(
                f"{name}님은 {MONTH_WINDOWS[month_role]}에 이야기를 시작해 보세요."
            )
            season_refs.append(month_ref)
        else:
            seasonal.append(f"{name}님은 절기 경계에 태어나 달의 기준을 보류했어요. 함께하기 편했던 시간대는 실제 경험에서 골라 보세요.")

    def tool_priority(owner):
        ref = directions.get(owner)
        return (bool(ref and facts[ref]["kind"] == "육충"), bool(ref),
                tuple(value or "" for value in charts[owner]["pillars"].values()), payload["names"][owner])
    tool_owner = max(names, key=tool_priority)
    tool_ref = f"{tool_owner}.palace"
    color = ELEMENT_COLORS[charts[tool_owner]["element"]]
    action = ROLE_TOOLS[roles[tool_owner]]
    tool_refs = [tool_ref, f"{tool_owner}.day.stem"]
    if ref := directions.get(tool_owner):
        _, other, _, month_ref = day_month_view(ref, facts, charts)
        habit = facts[month_ref]["ten_god"]
        practice = {
            ("편인", "식신"): "상대가 지친 날에는 찻잔을 함께 놓고 바로 이야기하고 싶으면 잔을 손에 들어 보세요. 잔을 옆에 두면 손을 보태 주되 이야기는 본인이 잔을 들 때까지 기다려 주세요.",
            ("비견", "식신"): "두 종류의 찻잔을 꺼내 상대가 하나를 직접 고르게 해 보세요. 평소 먼저 챙겨 주는 사람도 결정할 몫을 남겼을 때 그 도움이 어떻게 받아들여지는지 볼 수 있어요.",
            ("편재", "상관"): "자주 가는 산책길에서 서로 한 가지씩 다른 길을 제안하고, 갈림길에서 한 번 직접 걸어 보세요. 평소 방식을 바꾸자는 사람이 이유를 말하면 상대는 걸어 본 뒤 어떤 점이 나았는지 말할 수 있어요.",
            ("식신", "편인"): "잠시 대화를 쉬는 동안 상대가 자주 쓰는 컵에 물을 채워 보세요. 생각을 정리할 시간과 그사이에도 이어지는 돌봄을 한 번에 전할 수 있어요.",
            ("정관", "정인"): "둘만의 작은 약속을 공유 물건 하나에 연결해 보세요. 함께 쓰는 열쇠를 제자리에 둘 수 없는 사정이 생기면 두 사람 모두 먼저 알려 주는 식이에요.",
        }
        if (roles[tool_owner], habit) in practice:
            action = practice[roles[tool_owner], habit]
            tool_refs.extend([ref, month_ref])
    tool = f"{CHART_SYMBOLS[charts[tool_owner]['day_master']]['element_name']}의 전통 상징색은 {with_particle(color, '이에요', '예요')}. 색을 곁들인다면 두 사람이 알아볼 표식에 써 보세요."
    timing = []
    for ref in structural:
        kind = facts[ref]["kind"]
        if ref in directions.values():
            owner, other, _, _ = day_month_view(ref, facts, charts)
            if kind == "육충":
                timing.append(f"{names[owner]}님은 불편했던 일이 지난 뒤에도 {ROLE_CUES[roles[owner]]} 상대의 뜻을 더 잘 알아들을 수 있었는지 돌아보세요.")
            else:
                timing.append(f"{names[other]}님은 이번에는 자연스럽게 해 준 행동 중에, {names[owner]}님이 다음에도 받고 싶어 하는 배려가 무엇인지 들어 보세요.")
        elif kind == "육합" and {source["pillar"] for source in facts[ref]["sources"]} == {"day"}:
            timing.append("둘 다 여유 있는 날, 최근 상대에게 받은 배려 중 기억에 남는 일을 하나씩 이야기해 보세요.")
        elif kind in {"육합", "삼합"}:
            timing.append("두 사람 모두 편했다고 기억하는 때가 있다면, 그때의 여건 중 다음 만남에도 마련할 수 있는 것을 하나 골라 보세요.")
        else:
            timing.append("서로 기대가 달랐던 때가 있다면, 그 일 자체가 지나고 다시 말할 여유가 있을 때 각자 무엇을 기준으로 삼았는지 돌아보세요.")
    timing = list(dict.fromkeys(timing))
    if not timing:
        timing.append("두 사람 모두 대화가 편했던 때를 떠올려 보세요. 그때와 비슷한 여건을 다음 만남에도 마련할 수 있는지 살펴보세요.")
    extensions = list(dict.fromkeys(ref for p in pair for ref in p["evidence_ids"]
                      if ref not in structural and facts[ref].get("kind") == "삼형"))
    if extensions:
        timing.append("새 방법을 써 본 뒤 원래 맡던 일을 한 사람이 더 떠안았다면, 다음에는 바꿀 행동의 범위를 좁혀 보세요.")
    if len(season_refs) == 2 and not structural:
        timing.append("한 사람에게만 편한 시간이면 짧게 말을 나눌 수 있는 때부터 함께 골라 보세요.")
    if len(timing) == 1:
        timing.append("다음에도 같은 때가 편할지는 한 번 해 본 뒤 서로 물어보세요.")
    advice = [
        paragraph(key_refs, *keys, heading="두 개의 열쇠", lead=True),
        paragraph(practice_refs["a"], harmony[0], heading="조화 오행"),
        paragraph(practice_refs["b"], harmony[1]),
        paragraph(tool_refs, action, tool, heading="색과 물건"),
        paragraph([*season_refs, "a.coverage", "b.coverage"], *seasonal, heading="우리의 계절"),
        paragraph([*season_refs, *structural, *extensions, "a.coverage", "b.coverage"], *timing),
    ]
    story_refs = [*structural, *element_refs, *key_refs]
    event = STORY_EVENTS[couple["id"]]
    story_roles = roles.copy()
    if paired_role:
        for owner, other in (("a", "b"), ("b", "a")):
            story_roles[owner] = facts[f"{owner}.reads.{other}.palace"]["ten_god"]
    cue_a, cue_b = (ROLE_CUES[story_roles[owner]] for owner in names)
    if cue_a == cue_b:
        analogy = f"두 분도 {cue_a} 상대의 마음을 알아보기 쉬운지, 그때 각자 어떤 행동이 기억에 남는지 이야기해 볼 수 있어요."
    else:
        analogy = f"{names['a']}님은 {cue_a}, {names['b']}님은 {cue_b} 서로의 마음을 알아보기 쉬운지 비교해 볼 수 있어요."
    story_link = STORY_LINKS[couple["id"]]
    for ref in directions.values():
        owner, other, palace_ref, month_ref = day_month_view(ref, facts, charts)
        need, habit = facts[palace_ref]["ten_god"], facts[month_ref]["ten_god"]
        receiver, sender = names[owner], names[other]
        connection = (couple["id"], need, habit, facts[ref]["kind"])
        if connection == ("c06", "편인", "식신", "육충"):
            analogy = f"{sender}님이 지친 날 손을 보태는 일이 대화를 여는 친절이라면, {receiver}님에게는 저녁을 챙겨 주면서도 사정을 말할 여유를 남겨 줄 때 그 친절이 더 잘 닿을 수 있어요."
            story_refs.extend([palace_ref, month_ref])
            break
        if connection == ("c01", "비견", "식신", "육충"):
            analogy = f"{sender}님이 먼저 도우려 할 때 {receiver}님도 그 도움을 어떤 방식으로 받고 싶은지 말할 수 있다면, 먼저 건넨 마음이 두 사람이 함께 고른 행동으로 이어질 수 있어요."
            story_refs.extend([palace_ref, month_ref])
            break
        if connection == ("c01", "편재", "상관", "육충"):
            analogy = f"{sender}님이 먼저 연락이 뜸해진 일을 꺼낸다면, {receiver}님이 먼저 안부를 물을 수 있는 날을 직접 고르는 행동이 마음을 이어 갈 단서가 될 수 있어요."
            story_refs.extend([palace_ref, month_ref])
            break
        if connection == ("c02", "식신", "편인", "육합"):
            analogy = f"{sender}님이 생각을 정리할 여유를 갖되 {receiver}님이 혼자 수습할 일에 손을 보태면, 대화를 쉬는 동안에도 상대에게 배려가 닿을 수 있어요."
            story_refs.extend([palace_ref, month_ref])
            break
    story_refs.extend(f"{owner}.reads.{other}.palace" for owner, other in (("a", "b"), ("b", "a")) if paired_role)
    pair.append(paragraph(story_refs, f"『{couple['work']}』의 {couple['name']} 이야기에서 {event}.",
                          f"{story_link}.",
                          analogy,
                          heading="작품 속 닮은 커플"))
    manuscript = {"chapters": [
        {"title": "두 사람의 사주팔자", "paragraphs": first},
        {"title": "두 사람의 궁합", "paragraphs": pair},
        {"title": "두 사람을 위한 조언", "paragraphs": advice},
    ]}
    audit = validate(manuscript, facts, names, couple, story_chapter=2)
    check_advice(manuscript["chapters"])
    check_trial_focus(manuscript["chapters"], focus)
    audit["relationship_focus"] = focus
    audit["story_analogy"] = {"couple_id": couple["id"], "event": event,
                              "evidence_ids": list(dict.fromkeys(story_refs))}
    display = {owner: f"{payload['names'][owner]}님" for owner in names}
    if display["a"] == display["b"]:
        display["a"] += "(가)"
        display["b"] += "(나)"
    labels = {f"{marker}님": display[owner] for owner, marker in names.items()}
    for chapter in manuscript["chapters"]:
        for p in chapter["paragraphs"]:
            for field in ("heading", "text"):
                if p[field]:
                    p[field] = re.sub(r"[ⓐⓑ]님", lambda match: labels[match[0]], p[field])
    return {**manuscript, "audit": audit, "mode": "local"}
