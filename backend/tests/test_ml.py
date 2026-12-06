"""Checks for the rent-pressure classifier's data handling (no model fitting here)."""
from ml.train_rent_pressure import FEATURES, TEST_YEARS, TRAIN_YEARS, VAL_YEARS, build_panel


def test_panel_has_features_and_balanced_target():
    panel = build_panel()
    assert set(FEATURES) <= set(panel.columns)
    assert panel[FEATURES].notna().all().all()
    for _, g in panel.groupby("year"):
        assert 0.4 <= g.y.mean() <= 0.6          # above/below the yearly median


def test_time_split_is_disjoint_and_ordered():
    assert max(TRAIN_YEARS) < min(VAL_YEARS) < min(TEST_YEARS)
    assert not set(TRAIN_YEARS) & set(TEST_YEARS)


def test_features_use_only_past_years():
    panel = build_panel()
    row = panel.iloc[0]
    # g_last is growth T-2 -> T-1, the target is growth T-1 -> T: they must differ in general
    assert not (panel["g_last"] == panel["target_growth"]).all()
    assert "target_growth" not in FEATURES and "y" not in FEATURES
