"""Shared fixtures: synthetic cubes whose values encode their own coordinates."""
import iris.cube
import numpy as np
import pytest
from iris.coords import DimCoord

from viewnc.app import app
from viewnc.iris_loader import cubelist_metadata
from viewnc.state import app_state, loc_series_cache

LAT = np.arange(90, -91, -5.0)          # north → south
LON = np.arange(0, 360, 5.0)            # 0–360 convention
# Mid-month days for Jan 2001 … Dec 2002 (non-leap years)
DAYS = np.array([y * 365 + d for y in range(2)
                 for d in (14, 45, 73, 104, 134, 165, 195, 226, 257, 287, 318, 348)], float)


def lat_coord(points=LAT):
    return DimCoord(points, standard_name="latitude", units="degrees")


def lon_coord(points=LON):
    return DimCoord(points, standard_name="longitude", units="degrees")


def time_coord(points=DAYS):
    return DimCoord(points, standard_name="time", units="days since 2001-01-01")


def make_cube(data, *coords, name="v", units="K"):
    return iris.cube.Cube(
        data, long_name=name, units=units,
        dim_coords_and_dims=[(c, i) for i, c in enumerate(coords) if c is not None],
    )


@pytest.fixture
def cube4d():
    """(time, pressure, lat, lon): value = lon + 1000*month + 20000*level_index."""
    month = np.arange(24) % 12 + 1
    data = (LON[None, None, None, :] + 1000 * month[:, None, None, None]
            + 20000 * np.arange(4)[None, :, None, None]
            + np.zeros((1, 1, LAT.size, 1)))
    plev = DimCoord([1000.0, 850, 500, 200], long_name="pressure", units="hPa")
    return make_cube(data, time_coord(), plev, lat_coord(), lon_coord())


@pytest.fixture
def api():
    """Call the API against in-memory cubes: api(path, body, cubes=...)."""
    client = app.test_client()

    def call(path, body=None, cubes=None):
        if cubes is not None:
            cl = iris.cube.CubeList(cubes if isinstance(cubes, list) else [cubes])
            app_state.update(cubes=cl, metadata=cubelist_metadata(cl), filepath="test")
            loc_series_cache.clear()
        return client.get(path) if body is None else client.post(path, json=body)

    yield call
    app_state.update(cubes=None, metadata=None, filepath=None)
    loc_series_cache.clear()
