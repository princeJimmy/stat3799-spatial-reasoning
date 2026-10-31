#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

import requests


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:9059/v1/depth/metric-points")
    parser.add_argument("--image", required=True)
    parser.add_argument("--point", nargs=2, type=float, action="append", required=True)
    args = parser.parse_args()
    response = requests.post(
        args.url,
        json={"image_path": args.image, "points_norm": args.point, "window_size": 1, "reduction": "center"},
        timeout=1800,
    )
    response.raise_for_status()
    print(json.dumps(response.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

