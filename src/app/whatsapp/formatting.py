import re

MAX_MESSAGE_UNITS = 1600
SUPERSCRIPT = str.maketrans("0123456789+-−()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁽⁾")
SUBSCRIPT = str.maketrans("0123456789+-−()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₍₎")
MATH_PARTS = re.compile(
    r"(?P<fence>^\x60{3}[^\n]*\n(?P<code>.*?)^\x60{3}[ \t]*$)"
    r"|(?P<inline_code>\x60+[^\x60\n]+\x60+)"
    r"|\$\$(?P<display>.+?)\$\$|\\\[(?P<bracket>.+?)\\\]"
    r"|\\\((?P<paren>[^\n]+?)\\\)|(?<![\w$])\$(?P<inline>[^$\n]+?)\$(?![\w$])",
    re.MULTILINE | re.DOTALL,
)
SYMBOLS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "neq": "≠",
    "leq": "≤", "geq": "≥", "approx": "≈", "infty": "∞",
    "sum": "∑", "pi": "π", "mu": "μ", "sigma": "σ", "theta": "θ",
}


def scripts(text: str) -> str:
    text = re.sub(r"<(sup|sub)>([+\-−0-9()]+)</\1>",
                  lambda m: m[2].translate(SUPERSCRIPT if m[1] == "sup" else SUBSCRIPT), text)
    return re.sub(
        r"([_^])(?:\{([+\-−0-9()]+)\}|([+\-−]?[0-9]+)(?![\w.]))",
        lambda m: (m[2] or m[3]).translate(SUPERSCRIPT if m[1] == "^" else SUBSCRIPT),
        text,
    )


def equation(text: str) -> str:
    original = text.strip()
    text = re.sub(r"\\(?:left|right)(?=[()[\]|])", "", original)
    text = scripts(text)
    text = re.sub(r"\\(?:d?frac|tfrac)\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"(\1) / (\2)", text)
    text = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"√(\1)", text)
    text = re.sub(r"\\hat\s*\{([A-Za-z])\}", r"\1̂", text)
    text = re.sub(r"\\([A-Za-z]+)", lambda m: SYMBOLS.get(m[1], m[0]), text)
    return original if "\\" in text or "{" in text or "}" in text else text


def prose(text: str) -> str:
    text = scripts(text)
    text = re.sub(r"\*\*\*([^*\n]+)\*\*\*", r"*\1*", text)
    text = re.sub(r"\*\*([^*\n]+)\*\*|(?<!\w)__([^_\n]+)__(?!\w)",
                  lambda m: "*" + (m[1] or m[2]).strip() + "*", text)
    text = re.sub(r"~~([^~\n]+)~~", r"~\1~", text)
    text = re.sub(r"(?m)^ {0,3}#{1,6}[ \t]+(.+)$",
                  lambda m: "*" + m[1].strip().strip("*") + "*", text)
    return text


def format_whatsapp(text: str) -> str:
    text = text.replace("\r\n", "\n")
    output = []
    start = 0
    for match in MATH_PARTS.finditer(text):
        output.append(prose(text[start:match.start()]))
        if match["inline_code"]:
            output.append(match[0])
        elif match["fence"]:
            output.append("\x60\x60\x60" + match["code"].strip("\n") + "\x60\x60\x60")
        elif match["display"] or match["bracket"]:
            output.append("\n\x60\x60\x60" + equation(match["display"] or match["bracket"]) + "\x60\x60\x60\n")
        elif match["paren"] or not match["inline"].lstrip()[:1].isdigit() or re.search(
            r"[=+*/^_\\]", match["inline"]
        ):
            output.append("\x60" + equation(match["paren"] or match["inline"]) + "\x60")
        else:
            output.append(match[0])
        start = match.end()
    output.append(prose(text[start:]))
    return "".join(output).strip()


def whatsapp_parts(text: str) -> list[str]:
    text = format_whatsapp(text)
    parts = []
    while len(encoded := text.encode("utf-16-le")) > 2 * MAX_MESSAGE_UNITS:
        prefix = encoded[:2 * MAX_MESSAGE_UNITS].decode("utf-16-le", errors="ignore")
        # Split between lines or words before resorting to a hard cut.
        breaks = [prefix.rfind(separator) for separator in ("\n\n", "\n", " ")]
        cut = next((i for i in breaks if i >= len(prefix) // 2), len(prefix))
        # Keep a normal sized code or equation block together across messages.
        fence = prefix[:cut].rfind("\x60\x60\x60")
        if fence > 0 and prefix[:cut].count("\x60\x60\x60") % 2:
            cut = fence
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts
