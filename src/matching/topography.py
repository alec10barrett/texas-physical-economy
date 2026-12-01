"""Elevation and slope for a tract, from USGS 3D Elevation Program (3DEP).

Source: USGS The National Map, 3DEPElevation ImageServer (exportImage)
  https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer
The elevation grid for the tract's bounding box is downloaded as a 32-bit
TIFF (~4 m cells, bilinear resampling of the best available 3DEP data, 1 m
lidar where it exists) and slope is computed locally from it; only cells
inside the tract outline are counted. No GIS library is needed.
"""

import io
import math
import time

import numpy as np
import requests
from matplotlib.path import Path as MplPath
from PIL import Image

EXPORT_URL = ("https://elevation.nationalmap.gov/arcgis/rest/services/"
              "3DEPElevation/ImageServer/exportImage")
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
TARGET_CELL_M = 4.0
MAX_SIDE_PX = 900
M_TO_FT = 3.28084
NODATA = -9999.0
THRESHOLDS_PCT = (10, 15, 30)


def _download(bbox, width, height, timeout, retries=3):
    x0, y0, x1, y1 = bbox
    params = {
        "bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": 4326, "imageSR": 4326,
        "size": f"{width},{height}", "format": "tiff", "pixelType": "F32",
        "noData": NODATA, "interpolation": "RSP_BilinearInterpolation",
        "f": "image",
    }
    for attempt in range(retries):
        try:
            response = requests.get(EXPORT_URL, params=params,
                                    timeout=timeout,
                                    headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            if "image" not in response.headers.get("content-type", ""):
                raise requests.RequestException("no image returned")
            return np.array(Image.open(io.BytesIO(response.content)),
                            dtype=float)
        except (requests.RequestException, OSError):
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))


def terrain(rings, timeout=60, retries=3):
    outer = np.asarray(rings[0], dtype=float)[:, :2]
    (x0, y0), (x1, y1) = outer.min(axis=0), outer.max(axis=0)
    lat = (y0 + y1) / 2
    m_per_deg_x = 111_320 * math.cos(math.radians(lat))
    m_per_deg_y = 110_540
    width_m, height_m = (x1 - x0) * m_per_deg_x, (y1 - y0) * m_per_deg_y
    scale = max(width_m, height_m) / TARGET_CELL_M
    shrink = max(1.0, scale / MAX_SIDE_PX)
    w = max(20, int(width_m / TARGET_CELL_M / shrink))
    h = max(20, int(height_m / TARGET_CELL_M / shrink))
    dem = _download((x0, y0, x1, y1), w, h, timeout, retries)
    dem[dem <= NODATA + 1] = np.nan

    dx = width_m / dem.shape[1]
    dy = height_m / dem.shape[0]
    gy, gx = np.gradient(dem, dy, dx)
    slope_pct = np.hypot(gx, gy) * 100

    # Cell centers (row 0 is the north edge) inside the tract outline.
    cols = x0 + (np.arange(dem.shape[1]) + 0.5) * (x1 - x0) / dem.shape[1]
    rows = y1 - (np.arange(dem.shape[0]) + 0.5) * (y1 - y0) / dem.shape[0]
    cx, cy = np.meshgrid(cols, rows)
    points = np.column_stack([cx.ravel(), cy.ravel()])
    inside = np.zeros(len(points), dtype=int)
    for ring in rings:
        inside += MplPath(np.asarray(ring, dtype=float)[:, :2]
                          ).contains_points(points)
    mask = (inside % 2 == 1).reshape(dem.shape) & np.isfinite(slope_pct)
    if mask.sum() < 10:
        return None
    elev = dem[mask]
    slopes = slope_pct[mask]
    return {
        "elev_min_ft": float(np.nanmin(elev)) * M_TO_FT,
        "elev_max_ft": float(np.nanmax(elev)) * M_TO_FT,
        "relief_ft": float(np.nanmax(elev) - np.nanmin(elev)) * M_TO_FT,
        "median_slope_pct": float(np.median(slopes)),
        "steep_share": {pct: float((slopes > pct).mean())
                        for pct in THRESHOLDS_PCT},
        "cell_m": float((dx + dy) / 2),
        "cells": int(mask.sum()),
        # For finding the best building spot (matching/homesite.py): slope
        # per cell inside the tract (NaN outside), and the grid's extent.
        "slope_grid": np.where(mask, slope_pct, np.nan).astype(np.float32),
        "bbox": (float(x0), float(y0), float(x1), float(y1)),
        "cell_dx_m": float(dx), "cell_dy_m": float(dy),
    }
