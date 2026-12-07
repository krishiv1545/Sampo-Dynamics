from app.whatsapp.formatting import format_whatsapp, whatsapp_parts


def test_formula_and_whatsapp_emphasis():
    answer = r"""## Equation

1. **One output**: \((y_1 - \hat{y}_1)^2\)
2. **Scale**: $\frac{x_2^2}{10^{-3}}$ or <sup>−2</sup>.
3. Literal code: `a**2`.
"""
    result = format_whatsapp(answer)
    assert result.startswith("*Equation*")
    assert "1. *One output*: `(y₁ - ŷ₁)²`" in result
    assert "2. *Scale*: `(x₂²) / (10⁻³)`" in result
    assert "`a**2`" in result
    assert "or ⁻²." in result
    assert format_whatsapp("Prices: $10 and $20") == "Prices: $10 and $20"


def test_message_split_keeps_equation_together():
    text = "a" * 1590 + "\n\n$$x^{12} + y_0 = 3$$\n\n" + "🔹" * 810
    parts = whatsapp_parts(text)
    assert all(len(part.encode("utf-16-le")) <= 3200 for part in parts)
    assert any("```x¹² + y₀ = 3```" in part for part in parts)
    assert "".join(parts).count("🔹") == 810
