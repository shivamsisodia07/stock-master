"""Scan Dhan chart screenshots for prices near green demand zones.

Requires Pillow, NumPy, and Tesseract OCR. On Windows, Tesseract can be
installed with: winget install --id UB-Mannheim.TesseractOCR -e
"""

import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image, ImageEnhance


BASE = Path(__file__).resolve().parent
DEFAULT_SCREENSHOTS = BASE / "screenshots"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
OCR_SCALE = 3
HEADER_SCALE = 4


def find_tesseract(configured_path=None):
    if configured_path:
        executable = Path(configured_path)
        if not executable.is_file():
            raise FileNotFoundError(f"Tesseract executable not found: {executable}")
        return str(executable)

    executable = shutil.which("tesseract")
    if executable:
        return executable

    for program_files in (
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    ):
        candidate = Path(program_files) / "Tesseract-OCR" / "tesseract.exe"
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "Tesseract OCR is required. Install it with "
        "'winget install --id UB-Mannheim.TesseractOCR -e', "
        "then rerun this script."
    )


def ocr_image(image, executable, *arguments):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    result = subprocess.run(
        [executable, "stdin", "stdout", *arguments],
        input=buffer.getvalue(),
        capture_output=True,
        check=False,
    )
    if result.returncode:
        error = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Tesseract failed: {error or result.returncode}")
    return result.stdout.decode("utf-8", errors="replace")


def parse_price(text):
    value = re.sub(r"[^0-9.,]", "", text)
    if not value:
        raise ValueError(f"No price digits found in OCR text: {text!r}")
    if "." in value:
        value = value.replace(",", "")
    elif "," in value:
        integer, fraction = value.rsplit(",", 1)
        value = f"{integer}.{fraction}" if len(fraction) <= 2 else value.replace(",", "")
    try:
        return float(value)
    except ValueError as error:
        raise ValueError(f"Could not parse a price from OCR text: {text!r}") from error


def _price_candidates(text, axis_min, axis_max):
    scale_buffer = max((axis_max - axis_min) * 0.10, axis_max * 0.01)
    lower_bound = axis_min - scale_buffer
    upper_bound = axis_max + scale_buffer
    candidates = []
    for token in re.findall(r"\d[\d.,]*", text):
        digits = "".join(re.findall(r"\d", token))
        if not digits:
            continue
        integer = int(digits)
        for decimal_places in range(5):
            candidate = integer / (10**decimal_places)
            if lower_bound <= candidate <= upper_bound:
                candidates.append(candidate)
    return candidates


def read_current_price(image, executable, axis_min, axis_max, slope=None, intercept=None):
    width, height = image.size
    box = (
        int(width * 0.10),
        int(height * 0.04),
        int(width * 0.45),
        int(height * 0.09),
    )
    header = image.crop(box).resize(
        ((box[2] - box[0]) * HEADER_SCALE, (box[3] - box[1]) * HEADER_SCALE),
        Image.Resampling.LANCZOS,
    )
    text = ocr_image(header, executable, "--psm", "6")
    percent_position = text.find("%")
    if percent_position >= 0:
        text = text[:percent_position]
        parenthesis = text.rfind("(")
        if parenthesis >= 0:
            text = text[:parenthesis]
        change = re.search(r"[+-]\s*\d[\d.,]*\s*$", text)
        if change:
            text = text[: change.start()]

    candidates = _price_candidates(text, axis_min, axis_max)
    if not candidates:
        try:
            return read_current_price_from_axis(
                image,
                executable,
                axis_min,
                axis_max,
                slope,
                intercept,
            )
        except ValueError as axis_error:
            raise ValueError(
                "Could not read the current price from the chart header or price axis. "
                f"Header OCR: {text.strip()!r}; {axis_error}"
            ) from axis_error
    return candidates[-1]


def read_axis_ticks(image, executable):
    width, height = image.size
    box = (
        int(width * 0.925),
        int(height * 0.035),
        width,
        int(height * 0.80),
    )
    crop = image.crop(box).resize(
        ((box[2] - box[0]) * OCR_SCALE, (box[3] - box[1]) * OCR_SCALE),
        Image.Resampling.LANCZOS,
    )
    tsv = ocr_image(
        crop,
        executable,
        "--psm",
        "6",
        "tsv",
    )

    points = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        text = row["text"].strip()
        if not re.fullmatch(r"[0-9.,]+", text):
            continue

        token_width = int(row["width"])
        token_height = int(row["height"])
        if token_width < 45 or token_height < 15:
            continue

        try:
            confidence = float(row["conf"])
        except ValueError:
            continue
        if confidence < 15:
            continue

        price = parse_price(text)
        y = box[1] + (int(row["top"]) + token_height / 2) / OCR_SCALE
        points.append((price, y))

    return points


def fit_price_axis(points):
    slopes = [
        (price_b - price_a) / (y_b - y_a)
        for index, (price_a, y_a) in enumerate(points)
        for price_b, y_b in points[index + 1 :]
        if abs(y_b - y_a) >= 10
    ]
    if len(points) < 4 or not slopes:
        raise ValueError(f"Only {len(points)} usable price-axis labels were detected")

    slope = median(slopes)
    intercept = median(price - slope * y for price, y in points)
    residuals = [abs(price - (slope * y + intercept)) for price, y in points]
    price_span = max(price for price, _ in points) - min(price for price, _ in points)
    max_residual = max(abs(slope) * 6, median(residuals) * 3, price_span * 0.015)
    valid = [
        point
        for point, residual in zip(points, residuals)
        if residual <= max_residual
    ]
    if len(valid) < max(4, int(len(points) * 0.6)):
        raise ValueError(
            f"Price-axis OCR did not fit a consistent scale ({len(valid)}/{len(points)} labels)"
        )

    mean_y = sum(y for _, y in valid) / len(valid)
    mean_price = sum(price for price, _ in valid) / len(valid)
    denominator = sum((y - mean_y) ** 2 for _, y in valid)
    if not denominator:
        raise ValueError("Price-axis labels do not span enough vertical space")

    slope = sum(
        (y - mean_y) * (price - mean_price) for price, y in valid
    ) / denominator
    intercept = mean_price - slope * mean_y
    if slope >= 0:
        raise ValueError("Price-axis direction was not recognized")
    return slope, intercept, min(price for price, _ in valid), max(
        price for price, _ in valid
    )


def _kind_from_axis_colors(samples):
    for red, green, blue in samples:
        if red - green >= 60 and red - blue >= 40:
            return "current"
        if red - green >= 8 and red - blue >= 8:
            return "supply"
        if green - red >= 8 and abs(red - blue) <= 30:
            return "demand"
    return "neutral"


def _axis_label_kind(image, box, left, top, token_width, token_height):
    width, height = image.size
    y = min(height - 1, max(0, int(box[1] + (top + token_height / 2) / OCR_SCALE)))
    x_left = int(box[0] + left / OCR_SCALE - 3)
    x_right = int(box[0] + (left + token_width) / OCR_SCALE + 2)
    samples = [
        image.getpixel((min(width - 1, max(0, x)), y))
        for x in (x_left, x_right)
    ]
    return _kind_from_axis_colors(samples)


def _axis_label_kind_at_y(image, y):
    width, height = image.size
    pixel_y = min(height - 1, max(0, int(y)))
    samples = [
        image.getpixel((min(width - 1, int(width * ratio)), pixel_y))
        for ratio in (0.94, 0.965, 0.985)
    ]
    return _kind_from_axis_colors(samples)


def read_axis_price_labels(image, executable, slope, intercept, axis_ticks=None):
    width, height = image.size
    box = (
        int(width * 0.925),
        0,
        width,
        int(height * 0.80),
    )
    crop = image.crop(box).resize(
        ((box[2] - box[0]) * OCR_SCALE, box[3] * OCR_SCALE),
        Image.Resampling.LANCZOS,
    )
    tsv = ocr_image(
        crop,
        executable,
        "--psm",
        "11",
        "-c",
        "tessedit_char_whitelist=0123456789.,",
        "tsv",
    )

    labels = []
    tolerance = max(3.0, abs(slope) * 8)
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        text = row["text"].strip()
        if not re.fullmatch(r"\d[\d.,]*", text):
            continue
        try:
            confidence = float(row["conf"])
            price = parse_price(text)
            left = int(row["left"])
            top = int(row["top"])
            token_width = int(row["width"])
            token_height = int(row["height"])
        except (ValueError, KeyError):
            continue
        if confidence < 20 or token_width < 30 or token_height < 7:
            continue

        y = box[1] + (top + token_height / 2) / OCR_SCALE
        expected_price = slope * y + intercept
        if abs(price - expected_price) > tolerance:
            continue
        label = {
            "price": round(price, 2),
            "y": y,
            "kind": _axis_label_kind(
                image,
                box,
                left,
                top,
                token_width,
                token_height,
            ),
        }
        labels.append(label)

    for price, y in axis_ticks or []:
        expected_price = slope * y + intercept
        if abs(price - expected_price) > tolerance:
            continue
        label = {
            "price": round(price, 2),
            "y": y,
            "kind": _axis_label_kind_at_y(image, y),
        }
        if not any(
            existing["kind"] == label["kind"]
            and abs(existing["price"] - label["price"]) <= 0.01
            and abs(existing["y"] - label["y"]) <= 4
            for existing in labels
        ):
            labels.append(label)
    return labels


def read_current_price_from_axis(
    image,
    executable,
    axis_min,
    axis_max,
    slope=None,
    intercept=None,
):
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    height, width = pixels.shape[:2]
    x_start = int(width * 0.925)
    axis = pixels[:, x_start:]
    current_price_mask = (
        (axis[:, :, 0] >= 180)
        & (axis[:, :, 1] <= 130)
        & (axis[:, :, 2] <= 150)
        & (axis[:, :, 0].astype(np.int16) - axis[:, :, 1].astype(np.int16) >= 60)
    )
    active_rows = np.flatnonzero(np.sum(current_price_mask, axis=1) >= 8)
    runs = []
    for row in active_rows:
        if not runs or row - runs[-1][-1] > 2:
            runs.append([row])
        else:
            runs[-1].append(row)
    if not runs:
        raise ValueError("No current-price marker was detected on the price axis.")

    marker_rows = max(runs, key=len)
    y_start, y_end = marker_rows[0], marker_rows[-1] + 1
    marker_pixels = current_price_mask[y_start:y_end]
    columns = np.flatnonzero(np.any(marker_pixels, axis=0))
    if not len(columns):
        raise ValueError("The current-price marker has no readable label.")
    x_left = x_start + max(0, int(columns[0]) - 3)
    x_right = min(width, x_start + int(columns[-1]) + 4)
    crop = image.crop(
        (
            x_left,
            max(0, y_start - 3),
            x_right,
            min(height, y_end + 3),
        )
    ).convert("L")
    crop = crop.resize(
        (crop.width * 6, crop.height * 6),
        Image.Resampling.LANCZOS,
    )
    expected_price = (
        slope * ((y_start + y_end) / 2) + intercept
        if slope is not None and intercept is not None
        else None
    )
    ocr_results = []
    for page_segmentation_mode in ("7", "6", "8"):
        text = ocr_image(
            crop,
            executable,
            "--psm",
            page_segmentation_mode,
            "-c",
            "tessedit_char_whitelist=0123456789.,",
        )
        ocr_results.append(text.strip())
        candidates = _price_candidates(text, axis_min, axis_max)
        if expected_price is not None:
            candidates = [
                candidate
                for candidate in candidates
                if abs(candidate - expected_price) <= max(3.0, abs(slope) * 8)
            ]
        if candidates:
            return min(
                candidates,
                key=lambda candidate: (
                    abs(candidate - expected_price)
                    if expected_price is not None
                    else -candidate
                ),
            )
    raise ValueError(
        "Could not read the highlighted price-axis label: "
        + " / ".join(ocr_results)
    )


def read_zone_timeframe(image, executable, y_top, y_bottom, zone_type):
    width, height = image.size
    padding = max(8, int((y_bottom - y_top) * 0.15))
    box = (
        int(width * 0.78),
        max(0, int(min(y_top, y_bottom)) - padding),
        int(width * 0.935),
        min(height, int(max(y_top, y_bottom)) + padding),
    )
    crop = image.crop(box).convert("L")
    crop = crop.resize(
        (crop.width * 6, max(1, crop.height * 6)),
        Image.Resampling.LANCZOS,
    )
    crop = ImageEnhance.Contrast(crop).enhance(1.6)
    timeframe_pattern = re.compile(
        rf"\b(day|week|month|quarter|year|"
        rf"\d+\s*(?:m|h|d|w))\s+{zone_type}\b",
        re.IGNORECASE,
    )
    whitelist = (
        "tessedit_char_whitelist="
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-/ "
    )
    for page_segmentation_mode in ("7", "11"):
        text = ocr_image(
            crop,
            executable,
            "--psm",
            page_segmentation_mode,
            "-c",
            whitelist,
        )
        match = timeframe_pattern.search(text)
        if match:
            return match.group(1).strip().title()
    return None


def _snap_to_axis_tick(price, tick_size):
    if not tick_size:
        return price
    snapped = round(price / tick_size) * tick_size
    if abs(price - snapped) <= tick_size * 0.10:
        return snapped
    return price


def find_zone_bands(
    image,
    slope,
    intercept,
    axis_labels=None,
    executable=None,
    tick_size=None,
):
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    height, width = pixels.shape[:2]
    x_start, x_end = int(width * 0.03), int(width * 0.975)
    y_start, y_end = int(height * 0.035), int(height * 0.78)
    chart = pixels[y_start:y_end, x_start:x_end]

    red = chart[:, :, 0].astype(np.int16)
    green = chart[:, :, 1].astype(np.int16)
    blue = chart[:, :, 2].astype(np.int16)
    demand_fill = (
        (red >= 200)
        & (green >= 200)
        & (blue >= 200)
        & (green - red >= 5)
        & (green - red <= 30)
        & (np.abs(red - blue) <= 10)
    )
    supply_fill = (
        (red >= 200)
        & (green >= 190)
        & (blue >= 190)
        & (red - green >= 8)
        & (red - green <= 55)
        & (red - blue >= 8)
        & (red - blue <= 55)
    )

    def bands(fill, zone_type):
        active_rows = np.mean(fill, axis=1) >= 0.15
        row_numbers = np.flatnonzero(active_rows) + y_start
        runs = []
        for row in row_numbers:
            if not runs or row - runs[-1][-1] > 4:
                runs.append([row])
            else:
                runs[-1].append(row)

        zones = []
        markers = sorted(
            (
                label
                for label in (axis_labels or [])
                if label["kind"] == zone_type
            ),
            key=lambda label: label["y"],
        )
        for rows in runs:
            if rows[-1] - rows[0] < 4:
                continue
            run_top, run_bottom = rows[0], rows[-1] + 1
            run_markers = [
                marker
                for marker in markers
                if run_top - 8 <= marker["y"] <= run_bottom + 8
            ]
            unique_markers = {}
            for marker in run_markers:
                price = round(marker["price"], 2)
                previous = unique_markers.get(price)
                marker_error = abs(marker["y"] - (price - intercept) / slope)
                previous_error = (
                    abs(previous["y"] - (price - intercept) / slope)
                    if previous
                    else float("inf")
                )
                if marker_error < previous_error:
                    unique_markers[price] = marker
            ordered_markers = sorted(
                unique_markers.values(),
                key=lambda marker: marker["y"],
            )
            interval_count = 0
            for upper, lower in zip(ordered_markers, ordered_markers[1:]):
                midpoint = int(round((upper["y"] + lower["y"]) / 2))
                if (
                    lower["y"] - upper["y"] < 4
                    or midpoint < run_top
                    or midpoint >= run_bottom
                    or not active_rows[midpoint - y_start]
                ):
                    continue
                zone = {
                    "low": round(min(upper["price"], lower["price"]), 2),
                    "high": round(max(upper["price"], lower["price"]), 2),
                }
                if executable:
                    timeframe = read_zone_timeframe(
                        image,
                        executable,
                        upper["y"],
                        lower["y"],
                        zone_type,
                    )
                    if timeframe:
                        zone["timeframe"] = timeframe
                zones.append(zone)
                interval_count += 1
            if interval_count:
                continue

            price_at_top = slope * run_top + intercept
            price_at_bottom = slope * run_bottom + intercept
            top_marker = min(
                run_markers,
                key=lambda marker: abs(marker["y"] - run_top),
                default=None,
            )
            bottom_marker = min(
                run_markers,
                key=lambda marker: abs(marker["y"] - run_bottom),
                default=None,
            )
            if top_marker and abs(top_marker["y"] - run_top) <= 12:
                price_at_top = top_marker["price"]
            else:
                price_at_top = _snap_to_axis_tick(price_at_top, tick_size)
            if bottom_marker and abs(bottom_marker["y"] - run_bottom) <= 12:
                price_at_bottom = bottom_marker["price"]
            else:
                price_at_bottom = _snap_to_axis_tick(price_at_bottom, tick_size)
            zone = {
                "low": round(float(min(price_at_top, price_at_bottom)), 2),
                "high": round(float(max(price_at_top, price_at_bottom)), 2),
            }
            if executable:
                timeframe = read_zone_timeframe(
                    image,
                    executable,
                    run_top,
                    run_bottom,
                    zone_type,
                )
                if timeframe:
                    zone["timeframe"] = timeframe
            zones.append(zone)
        return zones

    return {
        "demand": bands(demand_fill, "demand"),
        "supply": bands(supply_fill, "supply"),
    }


def find_demand_zones(image, slope, intercept):
    return [
        (zone["low"], zone["high"])
        for zone in find_zone_bands(image, slope, intercept)["demand"]
    ]


def nearest_zone_status(price, zones, zone_type, near_percent):
    if not zones:
        return "NO DEMAND ZONE" if zone_type == "demand" else "NO SUPPLY ZONE", None

    def distance(zone):
        low, high = zone["low"], zone["high"]
        if low <= price <= high:
            return 0
        return low - price if price < low else price - high

    nearest = min(zones, key=distance)
    low, high = nearest["low"], nearest["high"]
    if low <= price <= high:
        return ("IN DEMAND" if zone_type == "demand" else "IN SUPPLY"), nearest
    if zone_type == "demand":
        if price < low:
            return "BELOW DEMAND", nearest
        gap_percent = (price - high) / high * 100
        return ("NEAR DEMAND" if gap_percent <= near_percent else "FAR"), nearest
    if price > high:
        return "ABOVE SUPPLY", nearest
    gap_percent = (low - price) / low * 100
    return ("NEAR SUPPLY" if gap_percent <= near_percent else "FAR"), nearest


def scan_image(path, executable, near_percent):
    with Image.open(path) as source:
        image = source.convert("RGB")

    axis = read_axis_ticks(image, executable)
    slope, intercept, axis_min, axis_max = fit_price_axis(axis)
    current_price = read_current_price(
        image,
        executable,
        axis_min,
        axis_max,
        slope,
        intercept,
    )
    axis_buffer = max((axis_max - axis_min) * 0.10, axis_max * 0.01)
    if not axis_min - axis_buffer <= current_price <= axis_max + axis_buffer:
        raise ValueError(
            f"Close price {current_price:.2f} is outside the OCR'd chart scale "
            f"({axis_min:.2f}–{axis_max:.2f})"
        )

    axis_labels = read_axis_price_labels(
        image,
        executable,
        slope,
        intercept,
        axis_ticks=axis,
    )
    neutral_ticks = sorted(
        {
            label["price"]
            for label in axis_labels
            if label["kind"] == "neutral"
        }
    )
    tick_steps = [
        round(second - first, 2)
        for first, second in zip(neutral_ticks, neutral_ticks[1:])
        if second > first
    ]
    tick_size = min(tick_steps) if tick_steps else None
    zones = find_zone_bands(
        image,
        slope,
        intercept,
        axis_labels=axis_labels,
        executable=executable,
        tick_size=tick_size,
    )
    demand_status, nearest_demand = nearest_zone_status(
        current_price, zones["demand"], "demand", near_percent
    )
    supply_status, nearest_supply = nearest_zone_status(
        current_price, zones["supply"], "supply", near_percent
    )
    nearest = nearest_demand
    gap_percent = None
    if nearest:
        low, high = nearest["low"], nearest["high"]
        gap_percent = (
            (low - current_price) / low * 100
            if current_price < low
            else (current_price - high) / high * 100
            if current_price > high
            else 0
        )

    inside_demand_timeframes = list(
        dict.fromkeys(
            zone["timeframe"]
            for zone in zones["demand"]
            if zone["low"] <= current_price <= zone["high"] and zone.get("timeframe")
        )
    )

    return {
        "symbol": path.stem,
        "price": current_price,
        "demand_zones": zones["demand"],
        "supply_zones": zones["supply"],
            "inside_demand_timeframes": inside_demand_timeframes,
        "demand_status": demand_status,
        "supply_status": supply_status,
        "zone": (nearest["low"], nearest["high"]) if nearest else None,
        "status": demand_status,
        "gap_percent": gap_percent,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Find screenshot prices inside or near green demand zones."
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=DEFAULT_SCREENSHOTS,
        help=f"folder of chart images (default: {DEFAULT_SCREENSHOTS})",
    )
    parser.add_argument(
        "--near-percent",
        type=float,
        default=2.0,
        help="maximum distance above a demand zone to count as near (default: 2%%)",
    )
    parser.add_argument(
        "--tesseract",
        help="path to tesseract.exe if it is not on PATH or in its usual install folder",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="write machine-readable scan results to stdout",
    )
    args = parser.parse_args()
    if args.near_percent < 0:
        parser.error("--near-percent must be zero or greater")
    if not args.dir.is_dir():
        parser.error(f"image folder does not exist: {args.dir}")

    images = sorted(
        path
        for path in args.dir.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not images:
        parser.error(f"no chart images found in {args.dir}")

    try:
        executable = find_tesseract(args.tesseract)
    except FileNotFoundError as error:
        parser.error(str(error))

    results = []
    errors = []
    for image_path in images:
        try:
            results.append(scan_image(image_path, executable, args.near_percent))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            errors.append((image_path.name, str(error)))

    if args.json:
        print(json.dumps({
            "scanned": len(images),
            "near_percent": args.near_percent,
            "results": results,
            "errors": [
                {"image": filename, "error": message}
                for filename, message in errors
            ],
        }))
    else:
        print(f"Scanned {len(images)} image(s); near threshold: {args.near_percent:.2f}%")
        print(f"{'SYMBOL':<14} {'PRICE':>12} {'DEMAND ZONE':>24} {'SUPPLY ZONE':>24}  RESULT")
        print("-" * 100)
        for result in results:
            demand = ", ".join(
                f"{zone['low']:.2f}–{zone['high']:.2f}"
                for zone in result["demand_zones"]
            ) or "-"
            supply = ", ".join(
                f"{zone['low']:.2f}–{zone['high']:.2f}"
                for zone in result["supply_zones"]
            ) or "-"
            print(
                f"{result['symbol']:<14} {result['price']:>12.2f} "
                f"{demand:>24} {supply:>24}  "
                f"{result['demand_status']} / {result['supply_status']}"
            )
        for filename, message in errors:
            print(f"ERROR {filename}: {message}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
