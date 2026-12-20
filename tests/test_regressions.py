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


def test_projected_metres_are_not_wrapped_as_longitude(api):
    from iris.coords import DimCoord
    x = np.arange(-1000.0, 1001, 500)
    y = np.arange(3) * 500.0
    cube = make_cube(x + np.zeros((3, 1)),
                     DimCoord(y, standard_name="projection_y_coordinate", units="m"),
                     DimCoord(x, standard_name="projection_x_coordinate", units="m"))
    r = api("/api/slice", {}, cubes=cube).get_json()
    assert r["meta"]["x"]["values"] == x.tolist()
    assert r["data"][0] == x.tolist()


# ── Downsampling ─────────────────────────────────────────────────────────────

def test_downsampled_axes_follow_the_data(api):
    lat = np.linspace(90, -90, 1801)
    lon = np.arange(0, 360, 0.25)
    cube = make_cube(lat[:, None] + np.zeros((1, lon.size)), lat_coord(lat), lon_coord(lon))
    r = api("/api/slice", {}, cubes=cube).get_json()
    ys, xs = r["meta"]["y"]["values"], r["meta"]["x"]["values"]
    assert (len(ys), len(xs)) == (len(r["data"]), len(r["data"][0]))
    assert len(ys) < 1801
    np.testing.assert_allclose([row[0] for row in r["data"]], ys)


# ── Date filters ─────────────────────────────────────────────────────────────

def _jja(lo, hi):
    return {"time": {"range": [lo, hi], "processor": "mean", "months": [6, 7, 8]},
            "pressure": {"range": [0, 0]}}


def test_netcdf_export_applies_date_filter(api, cube4d):
    import netCDF4
    r = api("/api/export/netcdf", {"constraints": _jja(0, 23)}, cubes=cube4d)
    with netCDF4.Dataset("mem", memory=r.data) as ds:
        assert float(ds["v"][0, 0]) == 7000


@pytest.mark.parametrize("path", ["slice", "stats", "export/csv", "export/netcdf"])
@pytest.mark.parametrize("rng", [(0, 2), (0, 0)])
def test_filter_matching_nothing_is_an_error(api, cube4d, path, rng):
    r = api(f"/api/{path}", {"constraints": _jja(*rng)}, cubes=cube4d)
    assert r.status_code == 400
    assert "Jun, Jul, Aug" in r.get_json()["error"]


def test_filter_matching_single_step(api, cube4d):
    r = api("/api/stats", {"constraints": _jja(6, 6)}, cubes=cube4d).get_json()
    assert r["min"] == 7000


# ── Spatial-mean time series ─────────────────────────────────────────────────

@pytest.mark.parametrize("level", [0, 2])
def test_timeseries_4d_uses_selected_level(api, cube4d, level):
    r = api("/api/timeseries", {"constraints": {"time": {"range": [0, 0]},
                                                "pressure": {"range": [level, level]}}},
            cubes=cube4d).get_json()
    assert len(r["time"]) == len(r["values"]) == 24
    np.testing.assert_allclose(r["values"][:3], LON.mean() + np.array([1000, 2000, 3000]) + 20000 * level)


def test_timeseries_mean_is_area_weighted_and_masks(api):
    lat2 = (LAT ** 2)[None, :, None] + np.zeros((24, 1, LON.size))
    data = np.ma.masked_array(lat2, mask=False)
    data[1] = np.ma.masked
    r = api("/api/timeseries", {}, cubes=make_cube(data, time_coord(), lat_coord(), lon_coord())).get_json()
    w = np.cos(np.deg2rad(LAT))
    assert r["values"][0] == pytest.approx((LAT ** 2 * w).sum() / w.sum())
    assert r["values"][1] is None


# ── Masked integers and non-finite values ────────────────────────────────────

def _strict(resp):
    import json

    def bad(tok):
        raise AssertionError(f"non-standard JSON token {tok}")
    assert resp.status_code == 200, resp.data
    return json.loads(resp.data, parse_constant=bad)


def test_masked_integer_variable(api):
    data = np.ma.masked_greater(np.arange(LAT.size * LON.size).reshape(LAT.size, LON.size), 100)
    cube = make_cube(data.astype("i2"), lat_coord(), lon_coord(LON - 180))
    r = _strict(api("/api/slice", {}, cubes=cube))
    assert r["data"][0][5] == 5 and r["data"][-1][-1] is None
    assert _strict(api("/api/stats", {}))["count_valid"] == 101


def test_masked_integer_location_series(api):
    data = np.ma.masked_equal(np.arange(24)[:, None, None] + np.zeros((1, LAT.size, LON.size), int), 3)
    cube = make_cube(data.astype("i2"), time_coord(), lat_coord(), lon_coord())
    r = _strict(api("/api/location_series", {"series_axis": "time"}, cubes=cube))
    assert r["values"][:5] == [0, 1, 2, None, 4]


def test_infinities_become_null(api):
    data = np.ones((24, LAT.size, LON.size))
    data[0, 0, 0] = np.inf
    data[0, 1, 1] = -np.inf
    cube = make_cube(data, time_coord(), lat_coord(), lon_coord(LON - 180))
    r = _strict(api("/api/slice", {}, cubes=cube))
    assert r["data"][0][0] is None
    assert (r["meta"]["vmin"], r["meta"]["vmax"]) == (1, 1)
    s = _strict(api("/api/stats", {}))
    assert (s["min"], s["max"], s["mean"]) == (1, 1, 1)
    _strict(api("/api/timeseries", {}))
    _strict(api("/api/location_series", {"x_val": -180, "y_val": 90, "series_axis": "time"}))


def test_2d_cube_latitude_profile(api):
    cube = make_cube(LAT[:, None] + np.zeros((1, LON.size)), lat_coord(), lon_coord())
    r = api("/api/location_series", {"x_val": 10, "y_val": 40,
                                     "series_axis": "latitude"}, cubes=cube).get_json()
    assert r["axis_name"] == "latitude"
    assert r["axis_values"] == r["values"] == LAT.tolist()


# ── Series export ────────────────────────────────────────────────────────────

def _series_body(**extra):
    s = {"label": "500 hPa · 40.00°N 90.00°E", "axis_values": ["2001-01-15", "2001-02-15"],
         "values": [1, None]}
    return {"axis_name": "time", "axis_units": "days since 2001-01-01", "units": "K",
            "name": "t", "series": [s, dict(s, values=[3, 4])], **extra}


def test_series_netcdf_same_point_twice(api):
    import netCDF4
    r = api("/api/export/series_netcdf", _series_body())
    assert r.status_code == 200, r.data
    with netCDF4.Dataset("mem", memory=r.data) as ds:
        data = [v for k, v in ds.variables.items() if k != "time"]
        assert [v[0] for v in data] == [1, 3]
        assert all(v.location.startswith("500 hPa") for v in data)


def test_series_netcdf_has_cf_time_axis(api):
    import iris.coords
    import netCDF4
    time = iris.coords.DimCoord(np.arange(24) * 30.0 + 15.25, standard_name="time",
                                units=__import__("cf_units").Unit("days since 2001-01-01", calendar="360_day"))
    cube = make_cube(np.zeros((24, LAT.size, LON.size)), time, lat_coord(), lon_coord())
    s = api("/api/location_series", {"series_axis": "time"}, cubes=cube).get_json()
    body = _series_body(axis_points=s["axis_points"], axis_calendar=s["axis_calendar"])
    body["series"] = [{"label": "a", "axis_values": s["axis_values"], "values": s["values"]}]
    with netCDF4.Dataset("mem", memory=api("/api/export/series_netcdf", body).data) as ds:
        t = ds["time"]
        assert (t.units, t.calendar) == ("days since 2001-01-01", "360_day")
        np.testing.assert_array_equal(t[:], time.points)


def test_netcdf_exports_leave_no_temp_files(api, cube4d, tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert api("/api/export/netcdf", {"constraints": FIRST}, cubes=cube4d).status_code == 200
    assert api("/api/export/series_netcdf", _series_body()).status_code == 200
    assert list(tmp_path.iterdir()) == []


# ── Loading files ────────────────────────────────────────────────────────────

def _save(cube, path):
    import iris
    iris.save(cube, str(path))
    return str(path)


def _monthly(start, stop, **attrs):
    t = np.arange(start, stop) * 30.0
    cube = make_cube(t[:, None, None] + np.zeros((1, LAT.size, LON.size)),
                     time_coord(t), lat_coord(), lon_coord())
    cube.attributes.update(attrs)
    return cube


def test_time_split_files_become_one_variable(tmp_path):
    from viewnc.iris_loader import load_files
    _save(_monthly(12, 24, history="second", tracking_id="b"), tmp_path / "a.nc")
    _save(_monthly(0, 12, history="first", tracking_id="a"), tmp_path / "b.nc")
    (cube,) = load_files(str(tmp_path / "*.nc"))
    assert cube.shape[0] == 24
    np.testing.assert_array_equal(cube.data[:, 0, 0], np.arange(24) * 30.0)


def test_different_experiments_are_not_joined(tmp_path):
    from viewnc.iris_loader import load_files
    _save(_monthly(0, 12, experiment_id="historical"), tmp_path / "a.nc")
    _save(_monthly(12, 24, experiment_id="ssp585"), tmp_path / "b.nc")
    assert len(load_files(str(tmp_path / "*.nc"))) == 2


@pytest.mark.parametrize("name", ["a,b.nc", "run[1].nc", "x?y*.nc"])
def test_special_characters_in_filenames(api, tmp_path, name):
    path = _save(_monthly(0, 2), tmp_path / name)
    for filepath in (path, [path]):
        r = api("/api/load", {"filepath": filepath})
        assert r.status_code == 200, r.data
        assert len(r.get_json()["cubes"]) == 1


def test_comma_separated_paths_still_work(tmp_path):
    from viewnc.iris_loader import resolve_paths
    a, b = (_save(_monthly(0, 2), tmp_path / n) for n in ("a.nc", "b.nc"))
    assert [str(p) for p in resolve_paths(f"{a}, {b}")] == [a, b]


# ── Unusual shapes ───────────────────────────────────────────────────────────

def test_single_longitude_is_not_transposed(api):
    cube = make_cube(LAT[:, None], lat_coord(), lon_coord([10.0]))
    r = api("/api/slice", {}, cubes=cube).get_json()
    assert r["data"] == [[v] for v in LAT]
    assert (r["meta"]["x"]["values"], len(r["meta"]["y"]["values"])) == ([10], LAT.size)


# ── File browser ─────────────────────────────────────────────────────────────

def test_browse_file_path_and_broken_link(api, tmp_path):
    f = tmp_path / "a.nc"
    f.touch()
    (tmp_path / "dangling.nc").symlink_to(tmp_path / "missing")
    for path in (tmp_path, f, tmp_path / "missing" / "deeper"):
        r = api(f"/api/browse?path={path}")
        assert r.status_code == 200
        assert r.get_json()["path"] == str(tmp_path.resolve())
        assert [x["name"] for x in r.get_json()["files"]] == ["a.nc"]


# ── Dimensions without coordinates ───────────────────────────────────────────

def test_leading_dimension_without_coordinate(api, tmp_path):
    data = np.arange(3)[:, None, None] * 100.0 + LAT[:, None] + np.zeros((1, 1, LON.size))
    path = _save(make_cube(data, None, lat_coord(), lon_coord()), tmp_path / "a.nc")
    meta = api("/api/load", {"filepath": path}).get_json()["cubes"][0]
    names = [c["name"] for c in meta["dim_coords"]]
    assert names == ["dim_0", "latitude", "longitude"]
    r = api("/api/slice", {"constraints": {"dim_0": {"range": [2, 2]}}}).get_json()
    assert r["data"][0][0] == 290
    r = api("/api/location_series", {"x_val": -90, "y_val": 40, "series_axis": "dim_0"}).get_json()
    assert r["values"] == [40, 140, 240]


def test_spatial_dimensions_without_coordinates(api):
    data = np.arange(24)[:, None, None] * 100.0 + np.arange(5)[:, None] * 10 + np.arange(6)
    cube = make_cube(data, time_coord())
    meta = api("/api/slice", {"constraints": {"time": {"range": [1, 1]}}}, cubes=cube).get_json()["meta"]
    assert (meta["x"]["name"], meta["y"]["name"]) == ("x_index", "y_index")
    for axis, want in (("time", [23, 123, 223]), ("x_index", [120, 121, 122]), ("y_index", [103, 113, 123])):
        r = api("/api/location_series", {"x_val": 3, "y_val": 2, "series_axis": axis,
                                         "constraints": {"time": {"range": [1, 1]}}}).get_json()
        assert r["values"][:3] == want, axis


# ── Vertical profile orientation ─────────────────────────────────────────────

@pytest.mark.parametrize("name, units, positive, down", [
    ("pressure", "hPa", None, True),
    ("depth", "m", None, True),
    ("height", "m", None, False),
    ("altitude", "m", None, False),
    ("model_level_number", "1", None, True),
    ("model_level_number", "1", "up", False),
    ("level", "m", "down", True),
])
def test_vertical_axis_direction(api, name, units, positive, down):
    from iris.coords import DimCoord
    z = DimCoord([1.0, 2, 3], long_name=name, units=units,
                 attributes={"positive": positive} if positive else None)
    cube = make_cube(np.zeros((3, LAT.size, LON.size)), z, lat_coord(), lon_coord())
    r = api("/api/location_series", {"series_axis": name}, cubes=cube).get_json()
    assert r["axis_points_down"] is down


# ── Invalid requests ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["slice", "stats", "timeseries", "location_series",
                                  "export/csv", "export/netcdf"])
@pytest.mark.parametrize("index", [-1, 1, 999])
def test_cube_index_out_of_range(api, cube4d, path, index):
    r = api(f"/api/{path}", {"cube_index": index}, cubes=cube4d)
    assert r.status_code == 400
    assert "out of range" in r.get_json()["error"]
