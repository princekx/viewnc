"""
routes/series.py – Location-series endpoint.

Blueprint: ``series_bp``
"""
from __future__ import annotations

import json
import logging

import numpy as np
from flask import Blueprint, jsonify, request
from iris.coords import DimCoord

from viewnc.iris_loader import (
    error_status,
    extract_slice,
    nearest_index,
    plot_axes,
    select_cube,
    to_float_array,
)
from viewnc.state import app_state, loc_series_cache

logger = logging.getLogger(__name__)

series_bp = Blueprint("series", __name__)


def _points_down(coord) -> bool:
    """
    True if a vertical coordinate increases towards the ground or sea floor, so
    that profiles must be drawn with the axis inverted.
    """
    positive = str(coord.attributes.get("positive", "")).lower()   # CF attribute
    if positive in ("up", "down"):
        return positive == "down"
    name = coord.name().lower()
    return "height" not in name and "altitude" not in name


@series_bp.route("/api/location_series", methods=["POST"])
def api_location_series():
    """
    Return a 1-D series at a clicked (x, y) grid location along all
    non-spatial (extra) dimensions.

    Body JSON:
        cube_index  : int
        x_val       : float  – clicked x coordinate value
        y_val       : float  – clicked y coordinate value
        constraints : dict   – same non-spatial constraints as /api/slice
        series_axis : str    – coordinate name chosen by the user (optional)
    """
    if app_state["cubes"] is None:
        return jsonify({"error": "No file loaded"}), 400

    body = request.get_json(force=True)
    cube_index  = int(body.get("cube_index", 0))
    x_val       = float(body.get("x_val", 0))
    y_val       = float(body.get("y_val", 0))
    constraints = body.get("constraints", {})

    try:
        cube        = select_cube(app_state["cubes"], cube_index)
        if cube.ndim < 2:
            return jsonify({"error": "Cube has fewer than 2 dimensions"}), 400

        # Spatial axes are the last 2 dimensions, extra coords everything before
        x_coord, y_coord = plot_axes(cube, app_state["cubes"])
        if x_coord is None or x_coord.ndim != 1:
            x_coord = DimCoord(np.arange(cube.shape[-1]), long_name="x_index")
        if y_coord is None or y_coord.ndim != 1:
            y_coord = DimCoord(np.arange(cube.shape[-2]), long_name="y_index")
        extra_coords = [c for c in cube.dim_coords if cube.coord_dims(c)[0] < cube.ndim - 2]

        # Find nearest grid indices for clicked location
        xpts = x_coord.points
        ypts = y_coord.points
        xi = nearest_index(x_coord, x_val)
        yi = nearest_index(y_coord, y_val)

        series_axis = body.get("series_axis") or None
        if not extra_coords and series_axis != y_coord.name():
            # 2-D cube: default to the zonal profile at the clicked latitude
            series_axis = x_coord.name()

        # ── Spatial series (latitude or longitude profile) ─────────────────────
        if series_axis in (x_coord.name(), y_coord.name()):
            data, slice_meta = extract_slice(app_state["cubes"], cube_index, constraints)
            xs = np.array(slice_meta["x"]["values"])
            ys = np.array(slice_meta["y"]["values"])

            if series_axis == x_coord.name():
                yi_s  = int(np.argmin(np.abs(ys - y_val)))
                row   = data[yi_s, :]
                values = row.tolist()
                return jsonify({
                    "axis_name":   x_coord.name(),
                    "axis_units":  str(x_coord.units),
                    "axis_values": xs.tolist(),
                    "values":      values,
                    "units":       str(cube.units),
                    "name":        cube.name(),
                    "x_val":       float(xs[int(np.argmin(np.abs(xs - x_val)))]),
                    "y_val":       float(ys[yi_s]),
                })
            else:
                xi_s  = int(np.argmin(np.abs(xs - x_val)))
                col   = data[:, xi_s]
                values = col.tolist()
                return jsonify({
                    "axis_name":   y_coord.name(),
                    "axis_units":  str(y_coord.units),
                    "axis_values": ys.tolist(),
                    "values":      values,
                    "units":       str(cube.units),
                    "name":        cube.name(),
                    "x_val":       float(xs[xi_s]),
                    "y_val":       float(ys[int(np.argmin(np.abs(ys - y_val)))]),
                })

        # ── Non-spatial (extra dim) series ─────────────────────────────────────
        if series_axis:
            match = next((c for c in extra_coords if c.name() == series_axis), None)
            series_coord = match if match else extra_coords[-1]
        else:
            series_coord = extra_coords[-1]

        # Build indexing tuple: the clicked point, and every other extra dim fixed
        idx_tuple = [0] * (cube.ndim - 2) + [yi, xi]
        for fc in extra_coords:
            dim = cube.coord_dims(fc)[0]
            if fc.name() == series_coord.name():
                idx_tuple[dim] = slice(None)
            else:
                c_spec  = constraints.get(fc.name(), {})
                lo      = (c_spec.get("range") or [None])[0]
                n_pts   = len(fc.points)
                idx_tuple[dim] = int(lo) if (lo is not None and 0 <= int(lo) < n_pts) else n_pts // 2

        # ── Cache check ────────────────────────────────────────────────────────
        _ckey = (
            cube_index,
            json.dumps(constraints, sort_keys=True, default=str),
            series_axis or "",
            xi, yi,
        )
        if _ckey in loc_series_cache:
            return jsonify(loc_series_cache[_ckey])

        # Single small disk read for lazy cubes
        series_vals = to_float_array(cube[tuple(idx_tuple)].data).tolist()

        # Format axis labels (time-aware)
        from viewnc.iris_loader import _is_time_coord, _fmt_date
        if _is_time_coord(series_coord):
            try:
                axis_vals = [_fmt_date(series_coord.units.num2date(p))
                             for p in series_coord.points]
            except Exception:
                axis_vals = series_coord.points.tolist()
        else:
            axis_vals = series_coord.points.tolist()

        _payload = {
            "axis_name":   series_coord.name(),
            "axis_units":  str(series_coord.units),
            "axis_values": axis_vals,
            # Raw numbers behind formatted dates, so exports keep a real axis
            "axis_points":   series_coord.points.tolist(),
            "axis_calendar": series_coord.units.calendar,
            "axis_points_down": _points_down(series_coord),
            "values":      series_vals,
            "units":       str(cube.units),
            "name":        cube.name(),
            "x_val":       float(xpts[xi]),
            "y_val":       float(ypts[yi]),
        }
        loc_series_cache[_ckey] = _payload
        return jsonify(_payload)

    except Exception as exc:
        logger.exception("Location series failed")
        return jsonify({"error": str(exc)}), error_status(exc)
