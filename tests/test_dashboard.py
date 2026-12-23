from pathlib import Path

DASHBOARD = (Path(__file__).resolve().parents[1] / "src" / "contest_hunter" / "static" / "state.html").read_text(encoding="utf-8")


def test_dashboard_loads_mingzat_from_google_fonts():
    assert "@import url('https://fonts.googleapis.com/css?family=Mingzat:700|Mingzat:400');" in DASHBOARD
    assert "font-family: 'Mingzat', ui-sans-serif, system-ui" in DASHBOARD
    assert "font-weight: 400;" in DASHBOARD
    assert "h1, h2, h3, h4, h5" in DASHBOARD
    assert "font-weight: 700;" in DASHBOARD


def test_dashboard_uses_requested_type_scale():
    assert "html { font-size: 100%; }" in DASHBOARD
    assert "h1 { font-size: 4.210rem;" in DASHBOARD
    assert "h2 { font-size: 3.158rem;" in DASHBOARD
    assert "h3 { font-size: 2.369rem;" in DASHBOARD
    assert "h4 { font-size: 1.777rem;" in DASHBOARD
    assert "h5 { font-size: 1.333rem;" in DASHBOARD
    assert "small { font-size: 0.750rem;" in DASHBOARD


def test_dashboard_uses_brand_palette():
    assert "--text: #130b19;" in DASHBOARD
    assert "--background: #fdfcfd;" in DASHBOARD
    assert "--primary: #8c58b6;" in DASHBOARD
    assert "--secondary: #d7a3d6;" in DASHBOARD
    assert "--accent: #c275b7;" in DASHBOARD
    assert "background: var(--background);" in DASHBOARD
    assert "color: var(--text);" in DASHBOARD
    assert "button.primary { background: var(--primary);" in DASHBOARD


def test_dashboard_keeps_legacy_orange_theme_out():
    assert "#e2572b" not in DASHBOARD
    assert "ui-serif" not in DASHBOARD
    assert "prefers-color-scheme: dark" not in DASHBOARD
