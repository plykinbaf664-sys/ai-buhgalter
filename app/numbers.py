"""Bounded literal money/rate decoding. The model chooses spans, never amounts."""
import re
from decimal import Decimal

from app.domain import UserProblem

UNITS = dict(zip(("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
    "семнадцать", "восемнадцать", "девятнадцать"), range(20)))
UNITS.update(одна=1, одну=1, две=2)
TENS = dict(zip(("двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"), range(20, 100, 10)))
HUNDREDS = dict(zip(("сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"), range(100, 1000, 100)))
SCALES = {"тысяча": 1000, "тысячи": 1000, "тысяч": 1000,
          "миллион": 1000000, "миллиона": 1000000, "миллионов": 1000000}


def explicit_tax_treatment(evidence: str, *, source: str | None = None) -> str | None:
    outside = re.search(r"\bout\s+of\s+scope\b|\bвне\s+(?:сферы|области|рамок)\b|\bаут\s+оф\s+скоуп\b", evidence, re.I)
    export = re.search(r"\bexport\b|\bэкспорт\w*\b", evidence, re.I)
    if outside and export:
        raise UserProblem("Укажите один налоговый режим.")
    if outside or export:
        negation = r"\b(?:not|no|не|нет)\b"
        if re.search(negation, evidence, re.I) or (source is not None and any(
                re.search(negation + r"\s+(?:\w+\s+){0,2}$", source[:match.start()], re.I)
                for match in re.finditer(re.escape(evidence), source, re.I))):
            raise UserProblem("Укажите нужный налоговый режим однозначно.")
        words = "|".join((*UNITS, *TENS, *HUNDREDS, *SCALES, "запятая"))
        number = r"(-?\d+(?:[.,]\d+)?|(?:" + words + r")(?:\s+(?:" + words + r"))*)"
        percentage = number + r"\s*(?:%|процент\w*|percent\b)"
        if source is not None:
            # If the model selects only the profile name, do not drop a directly
            # adjacent percentage from the user's original words.
            for match in re.finditer(re.escape(evidence), source, re.I):
                suffix = re.match(r"\s*\(?\s*" + percentage, source[match.end():], re.I)
                if suffix and explicit_decimal(suffix[1], places=3) != 0:
                    raise UserProblem("Этот налоговый режим требует ставку 0%.")
        rates = re.findall(r"(?<![\w.,-])" + percentage, evidence, re.I)
        if len(rates) != len(re.findall(r"%|\bпроцент\w*\b|\bpercent\b", evidence, re.I)) or any(
                explicit_decimal(rate, places=3) != 0 for rate in rates):
            raise UserProblem("Этот налоговый режим требует ставку 0%.")
        return "outside_scope" if outside else "export"
    return None


def explicit_tax_rate(evidence: str) -> tuple[Decimal, str] | None:
    """An explicit percentage outranks the model's guessed with/without-tax label."""
    matches = re.findall(r"\b(?:ндс|vat(?:\s+rate)?|налог\w*(?:\s+ставк\w*)?|ставк\w*)\s*[:=]?\s*(?:(?:на|to|в|of)\s+)?(.+?)\s*(?:%|процент\w*)", evidence, re.I)
    if not matches:
        return None
    if re.search(r"\b(?:без|не|not)\b|\bno\s+vat\b", evidence, re.I):
        raise UserProblem("НДС 0% и «Без НДС» — разные режимы. Укажите один из них.")
    literals = [(explicit_decimal(value.strip(), places=3), value.strip()) for value in matches]
    if len({rate for rate, _ in literals}) != 1:
        raise UserProblem("Укажите одну ставку НДС.")
    return literals[0]


def _integer(tokens):
    total = group = 0
    last_scale, last_rank = 10**9, 1000
    for token in tokens:
        if token in SCALES:
            scale = SCALES[token]
            if scale >= last_scale or group == 0 and last_rank != 1000:
                raise ValueError()
            total += (group or 1) * scale
            group, last_rank, last_scale = 0, 1000, scale
        else:
            value = (UNITS | TENS | HUNDREDS)[token]
            rank = 100 if value >= 100 else 10 if value >= 20 else 1
            if rank >= last_rank or last_rank == 10 and value >= 10 or value == 0 and len(tokens) > 1:
                raise ValueError()
            group += value
            last_rank = rank
    return total + group


def explicit_decimal(evidence: str, *, places: int = 2) -> Decimal:
    text = " ".join(evidence.casefold().replace("ё", "е").replace("\u00a0", " ").split()).strip()
    try:
        if len(text) > 200 or not text:
            raise ValueError()
        if re.fullmatch(r"(?:\d+|\d{1,3}(?: \d{3})+)(?:[.,]\d{1," + str(places) + r"})?", text):
            value = Decimal(text.replace(" ", "").replace(",", "."))
        else:
            tokens = text.split()
            if tokens.count("запятая") > 1:
                raise ValueError()
            if "запятая" in tokens:
                index = tokens.index("запятая")
                whole, fraction = tokens[:index], tokens[index + 1:]
                if not whole or not fraction:
                    raise ValueError()
                if all(t in UNITS and UNITS[t] < 10 for t in fraction):
                    digits = "".join(str(UNITS[t]) for t in fraction)
                else:
                    digits = str(_integer(fraction))
                if len(digits) > places:
                    raise ValueError()
                value = Decimal(str(_integer(whole)) + "." + digits)
            else:
                value = Decimal(_integer(tokens))
        if value < 0 or value > Decimal("999999999999.99"):
            raise ValueError()
        return value
    except (ValueError, KeyError, ArithmeticError):
        raise UserProblem("Укажите одно точное число: например 1500, 1500,50 или «тысяча пятьсот».") from None
