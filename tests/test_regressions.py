"""Regression tests for bugs found in the December 2026 end-to-end review."""
import numpy as np
import pytest
from conftest import LAT, LON, lat_coord, lon_coord, make_cube, time_coord

FIRST = {"time": {"range": [0, 0]}, "pressure": {"range": [0, 0]}}


# ── Location lookup on 0–360 grids ───────────────────────────────────────────

@pytest.mark.parametrize("lon", [90, -90, -10, -175, 180])
@pytest.mark.parametrize("axis", ["time", "pressure"])
def test_series_uses_clicked_longitude(api, cube4d, lon, axis):
    r = api("/api/location_series", {"x_val": lon, "y_val": 40, "constraints": FIRST,
                                     "series_axis": axis}, cubes=cube4d).get_json()
    assert r["values"][0] == 1000 + lon % 360


def test_2d_longitude_profile_matches_plotted_axis(api):
    cube = make_cube(LON + np.zeros((LAT.size, 1)), lat_coord(), lon_coord())
    r = api("/api/location_series", {"x_val": -90, "y_val": 40,
                                     "series_axis": "longitude"}, cubes=cube).get_json()
    assert r["x_val"] == -90
    assert r["axis_values"] == sorted(r["axis_values"])
    assert [v % 360 for v in r["axis_values"]] == r["values"]
