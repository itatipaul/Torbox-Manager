from torbox_manager.theme import LIGHT, LIGHT_ACCENTS, light_css


def test_light_css_replaces_all_semantic_palette_tokens():
    css = "\n".join(f"@define-color {name} #000000;" for name in LIGHT)
    rendered = light_css(css)
    for name, value in LIGHT.items():
        assert f"@define-color {name} {value};" in rendered


def test_light_css_uses_selected_accent_for_accent_tokens():
    rendered = light_css(
        "@define-color accent #000; @define-color accent_tint #000;",
        *LIGHT_ACCENTS["blue"],
    )
    assert "@define-color accent #1d4ed8;" in rendered
    assert "@define-color accent_tint rgba(29, 78, 216, 0.12);" in rendered


def test_light_css_leaves_unknown_tokens_unchanged():
    css = "@define-color custom #123456;"
    assert light_css(css) == css
