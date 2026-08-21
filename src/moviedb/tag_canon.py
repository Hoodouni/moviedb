"""Canonical movie tags: normalize detail names, drop noise, match queries.

Detail tags use free-text ``name`` (ids are unstable). Filter taxonomy masks
use a different vocabulary. This module is the local retrieval truth layer.
"""

from __future__ import annotations

from typing import Iterable

# Single-char traditional → simplified folds (str.maketrans requires len-1 keys).
_VARIANT_MAP = str.maketrans(
    {
        "後": "后",
        "們": "们",
        "員": "员",
        "語": "语",
        "與": "与",
        "為": "为",
        "無": "无",
        "體": "体",
        "時": "时",
        "長": "长",
        "間": "间",
        "東": "东",
        "車": "车",
        "門": "门",
        "開": "开",
        "關": "关",
        "髮": "发",
        "絲": "丝",
        "襪": "袜",
        "褲": "裤",
        "戲": "戏",
        "劇": "剧",
        "戀": "恋",
        "愛": "爱",
        "婦": "妇",
        "蕩": "荡",
        "媽": "妈",
        "壞": "坏",
        "學": "学",
        "業": "业",
        "寫": "写",
        "眞": "真",
        "顏": "颜",
        "騎": "骑",
        "乗": "乘",
        "藥": "药",
        "劑": "剂",
        "數": "数",
        "碼": "码",
        "馬": "马",
        "賽": "赛",
        "氣": "气",
        "題": "题",
        "薦": "荐",
        "優": "优",
        "內": "内",
        "對": "对",
        "單": "单",
        "獨": "独",
        "碼": "码",
        "圖": "图",
        "標": "标",
        "題": "题",
    }
)

# Manual multi-char folds (applied after translate of single chars where needed).
_MULTI_FOLDS: tuple[tuple[str, str], ...] = (
    ("背后插入", "后入"),
    ("站立后入", "后入"),
    ("背后位", "后入"),
    ("后背位", "后入"),
    ("口腔性交", "口交"),
    ("立即口交", "口交"),
    ("无套内射", "中出"),
    ("及膝袜", "过膝袜"),
    ("丝袜、过膝袜", "过膝袜"),
    ("连裤袜", "连裤袜"),
    ("高中女生", "jk"),
    ("女高中生", "jk"),
    ("女学生", "jk"),
    ("学生妹", "jk"),
    ("水手服", "制服"),
    ("校服", "制服"),
    ("制服外套", "制服"),
    ("口枷", "口球"),
    ("口塞", "口球"),
    ("单体作品", "单体"),
    ("单体影片", "单体"),
    ("薄马赛克", "薄马赛克"),
    ("数位马赛克", "数位马赛克"),
    ("无码破解", "无码破解"),
)

# Labels that are storefront noise, not content facets.
NOISE_TAGS: frozenset[str] = frozenset(
    {
        "人气标题",
        "店长推荐",
        "知名女优",
        "人氣標題",
        "店長推薦",
        "知名女優",
        # English format / storefront noise (javdatabase etc.)
        "hi-def",
        "hi def",
        "vr",
        "vr exclusive",
        "4k",
        "featured actress",
        "exclusive distribution",
        "exclusive",
        "hd",
        "high definition",
        "soy",  # placeholder never match real
    }
)

# Explicit synonym clusters → preferred canon key (simplified / ascii slug).
# Any member maps to the same canon. Include EN genres from quality sources.
_CLUSTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "后入",
        (
            "后入",
            "後入",
            "背后插入",
            "背後插入",
            "站立后入",
            "站立後入",
            "背后位",
            "背後位",
            "后背位",
            "後背位",
            "doggy",
            "doggy style",
            "from behind",
        ),
    ),
    (
        "制服",
        (
            "制服",
            "校服",
            "水手服",
            "制服外套",
            "school uniform",
            "uniform",
            "sailor uniform",
        ),
    ),
    (
        "jk",
        (
            "jk",
            "JK",
            "高中女生",
            "女高中生",
            "女学生",
            "女學生",
            "学生妹",
            "學生妹",
            "schoolgirl",
            "school girl",
            "joshi kousei",
        ),
    ),
    (
        "口球",
        ("口球", "口枷", "口塞", "ball gag", "gag"),
    ),
    (
        "口交",
        (
            "口交",
            "口腔性交",
            "立即口交",
            "blowjob",
            "blow job",
            "oral",
            "oral sex",
            "fellatio",
        ),
    ),
    (
        "中出",
        ("中出", "无套内射", "無套內射", "creampie", "nakadashi"),
    ),
    (
        "sm",
        ("sm", "SM", "bdsm", "BDSM", "ボンデージ"),
    ),
    (
        "拘束",
        (
            "拘束",
            "捆绑",
            "捆綁",
            "紧缚",
            "緊縛",
            "束缚",
            "束縛",
            "ropes & ties",
            "ropes and ties",
            "rope",
            "bondage",
            "tied",
            "restrained",
        ),
    ),
    (
        "调教",
        ("调教", "調教", "training", "slave training"),
    ),
    (
        "凌辱",
        ("凌辱", "凌●", "humiliation", "abuse"),
    ),
    (
        "深喉",
        ("深喉", "deep throat", "deepthroat"),
    ),
    (
        "巨乳",
        ("巨乳", "爆乳", "big tits", "big breasts", "large tits"),
    ),
    (
        "美乳",
        ("美乳", "beautiful tits", "beautiful breasts"),
    ),
    (
        "颜射",
        ("颜射", "顏射", "facial", "cumshot"),
    ),
    (
        "潮吹",
        ("潮吹", "squirting", "squirt"),
    ),
    (
        "女仆",
        ("女仆", "女僕", "女佣", "女僕", "maid"),
    ),
    (
        "美少女",
        ("美少女", "美少女电影", "beautiful girl", "pretty girl"),
    ),
    (
        "主观视角",
        ("主观视角", "主觀視角", "第一人称摄影", "第一人稱攝影", "pov", "point of view"),
    ),
    (
        "羞耻",
        ("羞耻", "羞恥", "embarrassment", "shame"),
    ),
    (
        "女教师",
        ("女教师", "女教師", "女教师", "female teacher", "teacher"),
    ),
    (
        "过膝袜",
        (
            "过膝袜",
            "過膝襪",
            "及膝袜",
            "及膝襪",
            "丝袜、过膝袜",
            "knee-high socks",
            "knee high socks",
            "kneehigh socks",
            "over-knee socks",
        ),
    ),
    (
        "迷你裙",
        ("迷你裙", "miniskirt", "mini skirt"),
    ),
    (
        "多p",
        ("多p", "多P", "乱交", "gangbang", "orgy", "group sex"),
    ),
    (
        "出轨",
        ("出轨", "出軌", "白天出轨", "白天出軌", "ntr", "affair", "cheating"),
    ),
    (
        "监禁",
        ("监禁", "監禁", "confinement", "imprisonment"),
    ),
    (
        "单体",
        (
            "单体",
            "单体作品",
            "單體作品",
            "sole",
            "single actress",
            "solowork",
            "solo work",
            "solo",
        ),
    ),
    (
        "接吻",
        ("接吻", "キス", "kiss", "kissing"),
    ),
    (
        "人妻",
        (
            "人妻",
            "married woman",
            "wife",
        ),
    ),
    (
        "姐姐",
        ("姐姐", "お姉さん", "older sister", "oneesan"),
    ),
    (
        "丝袜",
        (
            "丝袜",
            "絲襪",
            "连裤袜",
            "連褲襪",
            "pantyhose",
            "stockings",
            "tights",
        ),
    ),
    (
        "乳液",
        ("乳液", "ローション", "lotion", "oil"),
    ),
    (
        "角色扮演",
        ("角色扮演", "コスプレ", "cosplay", "costume"),
    ),
    (
        "女同",
        ("女同", "レズ", "lesbian", "lesbians", "yuri"),
    ),
    (
        "肛交",
        ("肛交", "アナル", "anal", "anal sex"),
    ),
    (
        "手淫",
        ("手淫", "手コキ", "handjob", "hand job"),
    ),
    (
        "乳交",
        (
            "乳交",
            "パイズリ",
            "paizuri",
            "titty fuck",
            "titfuck",
            "tit fuck",
            "boob fuck",
        ),
    ),
    (
        "女上位",
        ("女上位", "騎乗位", "骑乘位", "cowgirl", "woman on top"),
    ),
    (
        "正常位",
        ("正常位", "missionary"),
    ),
    (
        "舔阴",
        ("舔阴", "舔陰", "クンニ", "cunnilingus", "pussy licking"),
    ),
    (
        "手指插入",
        ("手指插入", "指マン", "finger fuck", "fingering"),
    ),
    (
        "素人",
        ("素人", "amateur"),
    ),
    (
        "偶像",
        ("偶像", "アイドル", "idol"),
    ),
    (
        "纪录片",
        ("纪录片", "紀錄片", "documentary"),
    ),
    (
        "戏剧",
        ("戏剧", "戲劇", "drama"),
    ),
    (
        "温泉",
        ("温泉", "溫泉", "hot spring", "hotspring", "onsen"),
    ),
    (
        "和服",
        ("和服", "kimono", "yukata", "浴衣"),
    ),
    (
        "泳装",
        ("泳装", "泳裝", "swimsuit", "bikini", "swimwear"),
    ),
    (
        "护士",
        ("护士", "護士", "ナース", "nurse"),
    ),
    (
        "ol",
        ("ol", "OL", "office lady", "office ladies"),
    ),
    (
        "白虎",
        ("白虎", "剃毛", "shaved", "shaved pussy", "hairless"),
    ),
)


def _fold_script(s: str) -> str:
    s = s.strip()
    s = s.translate(_VARIANT_MAP)
    # extra common trad→simp not covered by single-char map
    for a, b in (
        ("標題", "标题"),
        ("推薦", "推荐"),
        ("女優", "女优"),
        ("背後", "背后"),
        ("後入", "后入"),
        ("無套", "无套"),
        ("內射", "内射"),
        ("單體", "单体"),
        ("馬賽克", "马赛克"),
        ("數位", "数位"),
        ("無碼", "无码"),
        ("學生", "学生"),
        ("連褲襪", "连裤袜"),
        ("過膝", "过膝"),
        ("絲襪", "丝袜"),
        ("騎乘", "骑乘"),
        ("寫真", "写真"),
    ):
        s = s.replace(a, b)
    return s


def normalize_label(raw: str) -> str:
    s = _fold_script(str(raw or ""))
    s = s.strip().lower() if s.isascii() else s.strip()
    # lower only ascii parts
    if any("a" <= c.lower() <= "z" for c in s if c.isascii()):
        s = "".join(c.lower() if c.isascii() and c.isalpha() else c for c in s)
    return s


def is_noise(raw: str) -> bool:
    n = normalize_label(raw)
    if not n:
        return True
    noise_norm = {normalize_label(x) for x in NOISE_TAGS}
    if n in noise_norm:
        return True
    # folded Chinese noise
    folded = normalize_label(_fold_script(raw))
    if folded in noise_norm or folded in {"人气标题", "店长推荐", "知名女优"}:
        return True
    # English format tokens (substring-safe exact set only)
    return False


def _alias_to_canon() -> dict[str, str]:
    m: dict[str, str] = {}
    for canon, aliases in _CLUSTERS:
        c = normalize_label(canon)
        for a in aliases:
            m[normalize_label(a)] = c
        m[c] = c
    return m


_ALIAS = _alias_to_canon()


def to_canon(raw: str, *, known_only: bool = False) -> str | None:
    """Map one raw label to a canon key, or None if noise/empty.

    known_only=True (for external sources): only accept labels that hit a
    defined synonym cluster / multi-fold — never invent free-form canons.
    """
    if is_noise(raw):
        return None
    n = normalize_label(raw)
    if not n:
        return None
    if n in _ALIAS:
        return _ALIAS[n]
    # multi-fold table as soft map
    folded = _fold_script(raw).strip()
    folded_n = normalize_label(folded)
    for src, dst in _MULTI_FOLDS:
        if folded_n == normalize_label(src) or n == normalize_label(src):
            return _ALIAS.get(normalize_label(dst), normalize_label(dst))
    if known_only:
        return None
    return n


def canonize_names(names: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for name in names:
        c = to_canon(name)
        if c:
            out.add(c)
    return out


def expand_query_token(token: str) -> set[str]:
    """All raw/canon strings that should match a user query token."""
    c = to_canon(token) or normalize_label(token)
    out: set[str] = {c, normalize_label(token), token.strip()}
    for canon, aliases in _CLUSTERS:
        if normalize_label(canon) == c or c in {normalize_label(a) for a in aliases}:
            out.add(normalize_label(canon))
            out.update(normalize_label(a) for a in aliases)
            out.update(aliases)
    return {x for x in out if x}


def match_canons(
    movie_canons: set[str],
    query_tags: list[str],
    *,
    mode: str = "all",
) -> bool:
    if not query_tags:
        return True
    required = [to_canon(t) or normalize_label(t) for t in query_tags if str(t).strip()]
    required = [r for r in required if r]
    if not required:
        return True
    mode = (mode or "all").lower()
    if mode == "any":
        return any(r in movie_canons for r in required)
    return all(r in movie_canons for r in required)


def canonize_movie_tags(tags: object) -> set[str]:
    """From detail ``tags`` list of dicts/str → canon set."""
    names: list[str] = []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, dict) and t.get("name") is not None:
                names.append(str(t["name"]))
            elif isinstance(t, (str, int)):
                names.append(str(t))
    return canonize_names(names)


def unmapped_labels(labels: Iterable[str]) -> list[str]:
    """Return labels that fail known_only to_canon and are not noise.

    Preserves input order; de-duplicates by normalized form (first wins).
    """
    seen: set[str] = set()
    out: list[str] = []
    for raw in labels:
        if raw is None:
            continue
        s = str(raw).strip()
        if not s:
            continue
        if is_noise(s):
            continue
        if to_canon(s, known_only=True) is not None:
            continue
        key = normalize_label(s)
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out

