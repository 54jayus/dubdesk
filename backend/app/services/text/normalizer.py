"""规则化文本规范化：把数字、公式、单位、符号转成可朗读的中文。

设计要点：
- 结果确定、可单元测试，不依赖 LLM。
- 运算符先替换为私用区占位符，之后的步骤据此判断上下文（例如 3m 是「三米」还是「3 乘 m」）。
- 无法可靠判断的写法保持原样，并给出「待校对」提示。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.services.text import entities
from app.services.text.numbers import digits_to_cn, number_to_cn

# ---- 占位符 -------------------------------------------------------------
PLUS, MINUS, TIMES, DIV = "", "", "", ""
EQ, NE, APPROX, LE, GE, LT, GT = "", "", "", "", "", "", ""
PM, NEG, RATIO, TO = "", "", "", ""

_PLACEHOLDER_WORDS = {
    PLUS: "加", MINUS: "减", TIMES: "乘", DIV: "除以", EQ: "等于", NE: "不等于",
    APPROX: "约等于", LE: "小于等于", GE: "大于等于", LT: "小于", GT: "大于",
    PM: "正负", NEG: "负", RATIO: "比", TO: "到",
}
_OPS = "".join(_PLACEHOLDER_WORDS)

_OPERAND = r"[0-9A-Za-z)\]\ue2ff²³¹⁰⁴⁵⁶⁷⁸⁹πα-ωΑ-Ω%°]"
_OPERAND_RE = re.compile(_OPERAND)

# ---- 全角转半角（只转数字、字母和数学符号，保留中文标点） -------------------
_FW = {chr(c): chr(c - 0xFEE0) for c in range(0xFF10, 0xFF1A)}
_FW.update({chr(c): chr(c - 0xFEE0) for c in range(0xFF21, 0xFF3B)})
_FW.update({chr(c): chr(c - 0xFEE0) for c in range(0xFF41, 0xFF5B)})
_FW.update({"＋": "+", "－": "-", "＝": "=", "％": "%", "／": "/", "＜": "<", "＞": ">", "＾": "^"})
_FW["µ"] = "μ"  # 微符号 U+00B5 统一为希腊字母 μ，单位表按 μ 匹配
_FW_TABLE = str.maketrans(_FW)

# ---- 读法数据：config/text_rules/*.tsv ------------------------------------
RULES_DIR = Path(__file__).resolve().parents[4] / "config" / "text_rules"


def _read_tsv(name: str) -> list[list[str]]:
    rows = []
    for line in (RULES_DIR / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            rows.append(line.split("	"))
    return rows


_UNIT_ROWS = _read_tsv("units.tsv")
_MULTI_UNITS = {r[0]: r[1] for r in _UNIT_ROWS if r[2] == "multi"}
# 单字母单位容易与变量混淆（3m 可能是 3 乘 m），只在非算式上下文中转换
_SINGLE_UNITS = {r[0]: r[1] for r in _UNIT_ROWS if r[2] == "single"}
SUBJECTS = ("general", "math", "electrical")


def _symbol_tables() -> dict[str, dict[str, str]]:
    """按学科合成符号表：通用行打底，学科行覆盖。"""
    rows = _read_tsv("symbols.tsv")
    base = {r[0]: r[1] for r in rows if not r[2]}
    tables = {}
    for subject in SUBJECTS:
        table = dict(base)
        table.update({r[0]: r[1] for r in rows if r[2] == subject})
        tables[subject] = table
    return tables


_SYMBOL_TABLES = _symbol_tables()

_SUP_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
# 数值可以带上标幂次（3×10⁸ m/s）
_MULTI_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?(?:⁻?[" + _SUP_DIGITS + r"]+)?)\s?("
    + "|".join(re.escape(u) for u in sorted(_MULTI_UNITS, key=len, reverse=True))
    + r")(?![A-Za-z0-9²³])"
)
_SINGLE_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9." + _OPS + r"(^])(\d+(?:\.\d+)?)\s?([" + "".join(_SINGLE_UNITS) + r"])"
    r"(?![A-Za-z0-9²³(" + _OPS + r"])"
)

_CN_NUM_UNIT_RE = re.compile(
    r"([零一二两三四五六七八九十百千万点])\s?("
    + "|".join(re.escape(u) for u in sorted(_MULTI_UNITS, key=len, reverse=True) if len(u) >= 2)
    + r")(?![A-Za-z0-9²³])"
)

# 「单位」后面单独写的单位符号：压强的单位是 Pa → 帕
_NAMED_UNIT_RE = re.compile(
    r"(单位(?:是|为|：|:)?\s*)("
    + "|".join(re.escape(u) for u in sorted([*_MULTI_UNITS, *_SINGLE_UNITS], key=len, reverse=True))
    + r")(?![A-Za-z0-9²³])"
)

_RANGE_TAIL = (
    r"(?:[\u4e00-\u9fff%°℃]|"
    + "|".join(re.escape(u) for u in sorted([*_MULTI_UNITS, *_SINGLE_UNITS], key=len, reverse=True))
    + ")"
)

_SUPERSCRIPTS = {"²": "2", "³": "3", "¹": "1", "⁰": "0", "⁴": "4", "⁵": "5",
                 "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9"}

_MEASURE_AFTER_TWO = set("个只条本次种位名天年岁件张把台辆双份倍点万千百亿米克升秒小周元角组")

# 下标：Unicode 下标字符转成普通字符，并与主体隔开（D₀ → D 0，Iₒᵤₜ₁ → I out1）
_SUBSCRIPTS = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋ₐₑₒₓₔₕₖₗₘₙₚₛₜᵢᵣᵤᵥ", "0123456789+-aeoxəhklmnpstiruv", strict=True))
_SUBSCRIPT_RE = re.compile("[" + "".join(_SUBSCRIPTS) + "]+")

# 型号、标准号里的数字逐位读：DAC0832 → D A C 零八三二，GB/T 50063 → G B T 五零零六三
_CODE_DIGITS_RE = re.compile(r"(?<=[A-Za-z])\d{3,}")
# 字母、数字交替且数字夹在字母之间的型号：STC89C52 → S T C 八九 C 五二（R1、V2 这类编号不受影响）
_MODEL_CODE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]+\d+[A-Za-z][A-Za-z0-9]*")
# 绝对值：|x| → x的绝对值（只处理不含汉字的短算式）
ABS_MARK = "\ue2ff"  # 私用区字符，在 _OPERAND 中视为操作数
_ABS_RE = re.compile(r"\|([^|\u4e00-\u9fff，。]{1,20})\|")
# 三角函数后紧跟的角度：sin30° → sin 30度
_TRIG_DEG_RE = re.compile(r"(?<=sin|cos|tan|cot)(?=\d+(?:\.\d+)?°)")
_STANDARD_RE = re.compile(r"(?<![A-Za-z])((?:GB|JGJ|DL|JB|IEC|ISO)(?:/[TZ])?)\s*(\d+(?:[.\-]\d+)*)")
# 特服号码：拨 119 → 拨幺幺九
_HOTLINE_RE = re.compile(r"(拨打|拨|打|呼叫|电话)\s*(1[12]\d)(?!\d)")
# 大写字母之间的斜杠不是分数：A/D → A D，B/C/D → B C D
_LETTER_SLASH_RE = re.compile(r"(?<![A-Za-z])([A-Z]+(?:/[A-Z]+)+)(?![A-Za-z])")
# 序号前导零：第 01 讲 → 第1讲
_ORDINAL_ZERO_RE = re.compile(r"第\s*0+(\d+)\s*")

# 规范化后仍可能残留、需要人工校对的字符（汉字、字母、空格、常用标点以外的一切）
_UNHANDLED_RE = re.compile(
    r"\\[A-Za-z]+|[^\u4e00-\u9fffA-Za-z\s，。、；：？！“”‘’（）()《》【】—…·,.;:?!\"'\-]"
)


@dataclass
class NormalizeResult:
    text: str
    warnings: list[str] = field(default_factory=list)


def _prev_nonspace(s: str, i: int) -> str:
    j = i - 1
    while j >= 0 and s[j] == " ":
        j -= 1
    return s[j] if j >= 0 else ""


def _next_nonspace(s: str, i: int) -> str:
    j = i
    while j < len(s) and s[j] == " ":
        j += 1
    return s[j] if j < len(s) else ""


def _is_operand(ch: str) -> bool:
    return bool(ch) and bool(_OPERAND_RE.fullmatch(ch))


def _ranges(s: str) -> str:
    """数字范围读「到」：11–13分钟、5-20毫安、10～15。

    「–」「—」「~」「～」一律视为范围；ASCII「-」只在整句没有等号、且后面紧跟单位或汉字时视为范围，
    避免把算式 5-2=3 读成「五到二」。
    """
    s = re.sub(r"(?<![\dA-Za-z.)])(\d+(?:\.\d+)?)\s*[–—~～]\s*(?=\d)", lambda m: m.group(1) + TO, s)
    if "=" not in s and EQ not in s:
        s = re.sub(rf"(?<![\dA-Za-z.)^])(\d+(?:\.\d+)?)\s*-\s*(?=\d+(?:\.\d+)?\s*{_RANGE_TAIL})",
                   lambda m: m.group(1) + TO, s)
    return s


def _replace_operators(s: str, symbols: dict[str, str]) -> str:
    # 两个操作数之间的 //：电路中表示并联，数学中表示平行，读法取学科符号表
    s = re.sub(r"(?<=[0-9A-Za-z)])\s*//\s*(?=[0-9A-Za-z(])", symbols["//"], s)
    s = s.replace("<=", LE).replace(">=", GE).replace("!=", NE)
    s = s.replace("≤", LE).replace("≥", GE).replace("≠", NE).replace("≈", APPROX).replace("±", PM)
    s = s.replace("=", EQ).replace("÷", DIV).replace("×", TIMES).replace("+", PLUS)
    s = re.sub(r"(?<=[0-9A-Za-z)])\s*[*·]\s*(?=[0-9A-Za-z(])", TIMES, s)
    s = re.sub(rf"(?<={_OPERAND})\s*<\s*(?=[0-9A-Za-z(\-−])", LT, s)
    s = re.sub(rf"(?<={_OPERAND})\s*>\s*(?=[0-9A-Za-z(\-−])", GT, s)

    out: list[str] = []
    for i, ch in enumerate(s):
        if ch in "-−–":
            prev = _prev_nonspace(s, i)
            nxt = _next_nonspace(s, i + 1)
            if _is_operand(prev):
                out.append(MINUS)
                continue
            if nxt and (nxt.isdigit() or nxt.isascii() and nxt.isalpha() or nxt in "(√π"):
                out.append(NEG)
                continue
        out.append(ch)
    return "".join(out)


def _year_or_time(s: str) -> str:
    def year_range(m: re.Match[str]) -> str:
        a, b = m.group(1), m.group(2)
        if 1000 <= int(a) <= 2999 and 1000 <= int(b) <= 2999:
            return digits_to_cn(a) + TO + digits_to_cn(b)
        return m.group(0)

    s = re.sub(r"(?<!\d)(\d{4})\s*[-~～—–]\s*(\d{4})(?!\d)", year_range, s)
    s = re.sub(r"(?<=\d)\s*[:：]\s*(?=\d)", RATIO, s)
    return s


def _units(s: str) -> str:
    s = _TRIG_DEG_RE.sub(" ", s)
    s = _NAMED_UNIT_RE.sub(lambda m: m.group(1) + (_MULTI_UNITS.get(m.group(2)) or _SINGLE_UNITS[m.group(2)]), s)
    s = _MULTI_UNIT_RE.sub(lambda m: m.group(1) + _MULTI_UNITS[m.group(2)], s)
    s = _SINGLE_UNIT_RE.sub(lambda m: m.group(1) + _SINGLE_UNITS[m.group(2)], s)
    # 已写成中文数字的数值后面的单位：二十KHz → 二十千赫兹
    s = _CN_NUM_UNIT_RE.sub(lambda m: m.group(1) + _MULTI_UNITS[m.group(2)], s)
    return s


def _power_word(n: str) -> str:
    return {"2": "平方", "3": "立方"}.get(n, n + "次方")


def _powers(s: str) -> str:
    s = re.sub(
        r"\^\s*\(?\s*(" + NEG + r")?\s*(\d+)\s*\)?",
        lambda m: "的" + (NEG + m.group(2) + "次方" if m.group(1) else _power_word(m.group(2))),
        s,
    )
    s = re.sub(r"\^\s*([A-Za-z])", r"的\1次方", s)

    def sup(m: re.Match[str]) -> str:
        digits = "".join(_SUPERSCRIPTS[c] for c in m.group(2))
        # 指数直接写成中文：否则「2次方」会被数量词规则读成「两次方」
        if m.group(1):
            return "的负" + number_to_cn(digits, None) + "次方"
        # 科学计数法 10³ 读「十的三次方」，不读「十的立方」
        if re.search(r"(?<![\d.])10\s*$", s[:m.start()]):
            return "的" + number_to_cn(digits, None) + "次方"
        return "的" + _power_word(digits)

    s = re.sub("(⁻)?([" + "".join(_SUPERSCRIPTS) + "]+)", sup, s)
    return s


def _percent_fraction(s: str) -> str:
    s = re.sub(r"(?<=[一-鿿])\s*/\s*(?=[一-鿿])", "", s)  # 模/数转换 → 模数转换
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"百分之\1", s)
    # 分子或分母带括号：1/(2πRC) → 二派RC分之一，(a+b)/2 → 二分之a加b
    operand = r"√?(?:[A-Za-z]|\d+)"
    s = re.sub(r"\(([^()]+)\)\s*/\s*\(([^()]+)\)", r"\2分之\1", s)
    s = re.sub(rf"(?<![A-Za-z0-9/.√)])({operand})\s*/\s*\(([^()]+)\)", r"\2分之\1", s)
    s = re.sub(rf"\(([^()]+)\)\s*/\s*({operand})(?![A-Za-z0-9/.(])", r"\2分之\1", s)
    s = re.sub(
        r"(?<![A-Za-z0-9/.√])(√?(?:[A-Za-z]|\d+))\s*/\s*([A-Za-z]|\d+)(?![A-Za-z0-9/.])",
        r"\2分之\1",
        s,
    )
    return s


_NUM_RE = re.compile(r"(" + NEG + r")?(\d+)(?:\.(\d+))?")


def _numbers(s: str) -> str:
    def repl(m: re.Match[str]) -> str:
        neg, ip, fp = m.group(1), m.group(2), m.group(3)
        before = s[m.start() - 1] if m.start() > 0 else ""
        after = s[m.end():m.end() + 2]
        prefix = "负" if neg else ""
        year_after = s[m.end():m.end() + 4].lstrip(" ")  # 2026 年
        if fp is None and len(ip) == 4 and year_after.startswith("年") and not year_after.startswith("年级"):
            return prefix + digits_to_cn(ip)
        if fp is None and len(ip) >= 11:
            return prefix + digits_to_cn(ip)
        if (
            ip == "2" and fp is None and not neg and (not before or before not in "第点") and not before.isdigit()
            and not (before.isascii() and before.isalpha())  # V2组成 是编号，不读「两」
            and after[:1] in _MEASURE_AFTER_TWO and not after.startswith("分之")
            and not after.startswith("年级")
        ):
            return "两"
        return prefix + number_to_cn(ip, fp)

    return _NUM_RE.sub(repl, s)


_LETTER_RUN_RE = re.compile(r"(?<![A-Za-z])[A-Za-z]{2,}(?![A-Za-z])")
# 三角函数名读英文单词：国内课堂通行读法，未查到标准规定（教材只规定中文名称正弦、余弦、正切）
# 其余保持原样的小写词
_FUNC_WORDS = {"sin": "sine", "cos": "cosine", "tan": "tangent", "cot": "cotangent"}
_KEEP_WORDS = {"lg", "ln", "log", "exp", "max", "min", "lim", "out"}


def _spell_letters(s: str) -> str:
    """符号缩写逐字母读：UBE → U B E，rbe → r b e，Rb → R b。

    TTS 分词器会把连写字母当成英文单词读（UBE 读成一个音节）。以下视为符号、逐字母读：
    全大写且不超过 6 个字母；或不超过 3 个字母（rbe、ui、Pom）。
    Python、Modbus 这类较长的单词，以及 sin、log 等函数名保持为词。
    """

    def repl(m: re.Match[str]) -> str:
        w = m.group(0)
        if w.lower() in _FUNC_WORDS:
            return _FUNC_WORDS[w.lower()]
        if w.lower() in _KEEP_WORDS:
            return w
        uppers = sum(c.isupper() for c in w)
        # 全大写、或含两个以上大写（ICRc）不超过 6 个字母；或不超过 3 个字母
        is_symbol = ((w.isupper() or uppers >= 2) and len(w) <= 6) or len(w) <= 3
        return " ".join(w) if is_symbol else w

    return _LETTER_RUN_RE.sub(repl, s)


def _codes(s: str) -> str:
    s = _SUBSCRIPT_RE.sub(lambda m: " " + "".join(_SUBSCRIPTS[c] for c in m.group(0)) + " ", s)
    s = _ORDINAL_ZERO_RE.sub(r"第\1", s)
    s = _STANDARD_RE.sub(lambda m: m.group(1).replace("/", " ") + " " + digits_to_cn(m.group(2).replace(".", "点").replace("-", "杠")), s)
    s = _HOTLINE_RE.sub(lambda m: m.group(1) + digits_to_cn(m.group(2)).replace("一", "幺"), s)
    s = _CODE_DIGITS_RE.sub(lambda m: digits_to_cn(m.group(0)), s)
    s = _MODEL_CODE_RE.sub(lambda m: re.sub(r"\d+", lambda d: digits_to_cn(d.group(0)), m.group(0)), s)
    s = _LETTER_SLASH_RE.sub(lambda m: m.group(1).replace("/", " "), s)
    return s


def _protect_readings(s: str, readings: dict[str, str]) -> tuple[str, dict[str, str]]:
    """读法词条（HOLD → hold）先换成占位符，规范化后再还原，避免读法被再次处理。

    长词优先；字母词条要求前后不是字母（IC 不会匹配 ICBO 里的 IC）。
    """
    restore: dict[str, str] = {}
    for i, word in enumerate(sorted(readings, key=len, reverse=True)):
        if word.isascii():
            pattern = rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])"
        else:
            pattern = re.escape(word)
        key = f"{chr(0xE300 + i)}"  # 全用私用区字符，不会被数字、字母规则改动
        s, n = re.subn(pattern, key, s)
        if n:
            restore[key] = readings[word]
    return s, restore


def normalize(text: str, subject: str = "general", readings: dict[str, str] | None = None) -> NormalizeResult:
    """subject：general / math / electrical，决定 ∥、//、Ω 等符号的读法。readings：读法词典（写法 → 读法）。"""
    warnings: list[str] = []
    symbols = _SYMBOL_TABLES.get(subject, _SYMBOL_TABLES["general"])
    s = text.translate(_FW_TABLE)
    s, restore = _protect_readings(s, readings or {})
    s = re.sub(r"(?<=\d)．(?=\d)", ".", s)
    s = _codes(s)
    s = re.sub(r"(?<!\d)(\d{1,3}(?:,\d{3})+)(?![\d,])", lambda m: m.group(1).replace(",", ""), s)
    s = entities.convert(s)  # 日期、时间、金额等通用写法
    s = re.sub(r"^(\d+)-(\d+)(?=\s)", lambda m: m.group(1) + "杠" + m.group(2), s)  # 行首章节号 6-3
    s = _year_or_time(s)
    s = _ranges(s)
    # 绝对值先去掉竖线、在后面放占位符：竖线里的负号按「负」读，竖线外的运算符照常识别
    s = _ABS_RE.sub(lambda m: m.group(1).strip() + ABS_MARK, s)
    s = _replace_operators(s, symbols)
    s = s.replace(ABS_MARK, "的绝对值")
    s = _units(s)
    s = _powers(s)
    s = _percent_fraction(s)
    for sym, word in symbols.items():
        s = s.replace(sym, word)
    s = _numbers(s)
    s = re.sub(rf"\s*([{_OPS}])\s*", r"\1", s)  # 运算符两侧的空格不朗读
    for ph, word in _PLACEHOLDER_WORDS.items():
        s = s.replace(ph, word)
    s = _spell_letters(s)
    s = re.sub(r" {2,}", " ", s)
    s = re.sub(r" +(?=[，。、；：？！）」』])", "", s).strip()
    s = re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])", "", s)  # 汉字之间的空格会被读成停顿
    for key, reading in restore.items():
        s = s.replace(key, reading)

    leftovers = sorted(set(_UNHANDLED_RE.findall(s)))
    if leftovers:
        warnings.append("含未能自动转换的符号：" + " ".join(leftovers) + "，请人工校对读法")
    return NormalizeResult(text=s, warnings=warnings)
