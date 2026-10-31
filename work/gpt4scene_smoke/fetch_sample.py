#!/usr/bin/env python3
"""Fetch 1 BEV + uniformly spaced marked frames from public GPT4Scene ZIPs.

Never downloads a complete ZIP. Every GET uses HTTP Range, stream=True and
checks status 206, exact Content-Range and archive size before reading a body.
No credentials are used. Each body request and all received bytes are capped.

Requires Python 3.10+, requests and Pillow. Run: python3.12 fetch_sample.py
For other validation scenes, pass the official prepared-paths JSON with
--prepared-paths FILE --scene SCENE. A second run rechecks CRC/SHA and reuses
images that already match the remote ZIP directory.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import struct
import sys
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import requests
from PIL import Image

SOURCE = "https://huggingface.co/datasets/alexzyqi/GPT4Scene-All"
ARCHIVES = {
    "images_2D": {
        "file": "images_2D.zip", "size": 7649852374,
        "lfs_sha256": "1baeb7ae7e69cfa291aecfb0f2485d122ddc9f1b4ba905e16771f908f9d49a49",
    },
    "images_3D": {
        "file": "images_3D.zip", "size": 101709572,
        "lfs_sha256": "1ea7138140a5e0a4d934d3610e22c12560d4afdc916925bc26fec55dc336ffc6",
    },
}
DEFAULT_SCENE = "scene0011_00"
DEFAULT_FRAME_IDS = [0, 75, 150, 226, 301, 376, 452, 527, 602, 678, 753,
                     828, 904, 979, 1054, 1130, 1205, 1280, 1356, 1431,
                     1506, 1582, 1657, 1732, 1808, 1883, 1958, 2033,
                     2109, 2184, 2260, 2335]


class FetchError(Exception):
    """Safe error messages deliberately omit signed redirect URLs."""


class Budget:
    def __init__(self, request_limit: int, total_limit: int):
        self.request_limit = request_limit
        self.total_limit = total_limit
        self.received = 0
        self.requests: list[dict] = []

    def reserve(self, length: int):
        if length <= 0 or length > self.request_limit:
            raise FetchError(f"Range size {length} exceeds per-request cap {self.request_limit}")
        if self.received + length > self.total_limit:
            raise FetchError("Total transfer cap would be exceeded")


class RangeArchive:
    def __init__(self, label: str, budget: Budget, source: str = SOURCE):
        self.label, self.meta, self.budget = label, ARCHIVES[label], budget
        self.size = self.meta["size"]
        self.url = f"{source}/resolve/main/{self.meta['file']}"
        self.session = requests.Session()
        self.session.trust_env = False  # Do not consult .netrc or proxy credentials.
        self.session.headers.update({"Accept-Encoding": "identity", "User-Agent": "GPT4Scene-low-traffic-sample/1.0"})

    def get(self, start: int, length: int) -> bytes:
        if start < 0 or start + length > self.size:
            raise FetchError("Range falls outside expected archive size")
        self.budget.reserve(length)
        record = {"archive": self.meta["file"], "start": start,
                  "end": start + length - 1, "requested_bytes": length,
                  "received_bytes": 0}
        self.budget.requests.append(record)
        # Cache busting prevents an intermediary reusing a different Range's body.
        params = {"download": "true", "range_fetch": uuid.uuid4().hex}
        try:
            with self.session.get(self.url, params=params, headers={
                "Range": f"bytes={start}-{start + length - 1}", "Cache-Control": "no-cache"
            }, stream=True, timeout=(20, 60), allow_redirects=True) as response:
                record["status"] = response.status_code
                if response.status_code != 206:
                    raise FetchError(f"{self.meta['file']}: refused HTTP {response.status_code}; no response body read")
                cr = response.headers.get("Content-Range", "")
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", cr)
                if not match or tuple(map(int, match.groups())) != (start, start + length - 1, self.size):
                    raise FetchError(f"{self.meta['file']}: incorrect Content-Range; no response body read")
                cl = response.headers.get("Content-Length")
                if cl is not None and int(cl) != length:
                    raise FetchError("Unexpected Content-Length; no response body read")
                if response.headers.get("Content-Encoding", "identity").lower() not in ("", "identity"):
                    raise FetchError("Unexpected transport compression; no response body read")
                body = bytearray()
                # Read at most the advertised range, then one byte to detect overrun.
                while len(body) < length:
                    chunk = response.raw.read(min(65536, length - len(body)), decode_content=False)
                    if not chunk:
                        break
                    body.extend(chunk)
                    record["received_bytes"] += len(chunk)
                    self.budget.received += len(chunk)
                extra = response.raw.read(1, decode_content=False)
                if extra:
                    self.budget.received += 1
                    record["received_bytes"] += 1
                    raise FetchError("Range response exceeds advertised size")
                if len(body) != length:
                    raise FetchError("Truncated Range response")
                return bytes(body)
        except requests.RequestException:
            raise FetchError(f"Network request failed for {self.meta['file']} (redirect URL suppressed)") from None

    def span(self, start: int, length: int) -> bytes:
        chunks = []
        while length:
            n = min(length, self.budget.request_limit)
            chunks.append(self.get(start, n))
            start, length = start + n, length - n
        return b"".join(chunks)

    def directory(self) -> tuple[list[dict], dict]:
        tail_len = min(self.size, 65557)
        tail = self.get(self.size - tail_len, tail_len)
        pos = tail.rfind(b"PK\x05\x06")
        if pos < 0 or pos + 22 > len(tail):
            raise FetchError("ZIP EOCD not found")
        eocd = struct.unpack_from("<4s4H2IH", tail, pos)
        _, disk, cd_disk, entries_disk, entries, cd_len, cd_start, comment_len = eocd
        if pos + 22 + comment_len != len(tail) or disk or cd_disk:
            raise FetchError("Unsupported ZIP trailer or multiple disks")
        zip64 = entries == 0xffff or cd_len == 0xffffffff or cd_start == 0xffffffff
        if zip64:
            locator_pos = pos - 20
            if locator_pos < 0 or tail[locator_pos:locator_pos + 4] != b"PK\x06\x07":
                raise FetchError("ZIP64 locator not found")
            _, disk, record_offset, disks = struct.unpack_from("<4sIQI", tail, locator_pos)
            if disk or disks != 1:
                raise FetchError("Multi-disk ZIP64 unsupported")
            z = struct.unpack("<4sQ2H2I4Q", self.get(record_offset, 56))
            if z[0] != b"PK\x06\x06" or z[4] or z[5] or z[6] != z[7]:
                raise FetchError("Invalid ZIP64 central directory")
            entries, cd_len, cd_start = z[7], z[8], z[9]
        elif entries_disk != entries:
            raise FetchError("Multi-disk ZIP unsupported")
        if cd_len > self.budget.total_limit or cd_start + cd_len > self.size:
            raise FetchError("ZIP directory exceeds transfer limits")
        directory = self.span(cd_start, cd_len)
        result, pos = [], 0
        for _ in range(entries):
            if pos + 46 > len(directory):
                raise FetchError("Truncated ZIP central directory")
            c = struct.unpack_from("<4s6H3I5H2I", directory, pos)
            if c[0] != b"PK\x01\x02":
                raise FetchError("Invalid ZIP central-directory signature")
            flags, method, crc, compressed, raw_size = c[3], c[4], c[7], c[8], c[9]
            nlen, elen, clen, disk, offset = c[10], c[11], c[12], c[13], c[16]
            end = pos + 46 + nlen + elen + clen
            if end > len(directory):
                raise FetchError("Invalid ZIP entry lengths")
            name_bytes = directory[pos + 46:pos + 46 + nlen]
            name = name_bytes.decode("utf-8" if flags & 0x800 else "cp437")
            extra = directory[pos + 46 + nlen:pos + 46 + nlen + elen]
            cursor, zip64_extra = 0, None
            while cursor + 4 <= len(extra):
                tag, extra_len = struct.unpack_from("<HH", extra, cursor)
                data = extra[cursor + 4:cursor + 4 + extra_len]
                if len(data) != extra_len:
                    raise FetchError("Invalid ZIP extra field")
                if tag == 1:
                    zip64_extra = data
                cursor += 4 + extra_len
            if 0xffffffff in (raw_size, compressed, offset) or disk == 0xffff:
                if zip64_extra is None:
                    raise FetchError("ZIP64 entry metadata missing")
                cursor = 0
                values = [raw_size, compressed, offset, disk]
                for i, (value, sentinel, width) in enumerate(zip(values, [0xffffffff] * 3 + [0xffff], [8, 8, 8, 4])):
                    if value == sentinel:
                        if cursor + width > len(zip64_extra):
                            raise FetchError("Truncated ZIP64 metadata")
                        values[i] = int.from_bytes(zip64_extra[cursor:cursor + width], "little")
                        cursor += width
                raw_size, compressed, offset, disk = values
            if disk:
                raise FetchError("Multi-disk ZIP entry unsupported")
            result.append({"name": name, "flags": flags, "method": method,
                           "crc32": crc, "compressed_size": compressed,
                           "uncompressed_size": raw_size, "local_header_offset": offset})
            pos = end
        return result, {"zip64": zip64, "entries": entries, "directory_bytes": cd_len,
                        "directory_offset": cd_start, "directory_sha256": hashlib.sha256(directory).hexdigest()}

    def extract(self, entry: dict) -> bytes:
        if entry["flags"] & 1:
            raise FetchError("Encrypted member unsupported")
        if entry["uncompressed_size"] > 16 * 1024 * 1024:
            raise FetchError("Selected image exceeds decompression cap")
        start = entry["local_header_offset"]
        header = struct.unpack("<4s5H3I2H", self.get(start, 30))
        if header[0] != b"PK\x03\x04" or header[3] != entry["method"]:
            raise FetchError("Invalid local ZIP header")
        nlen, elen = header[-2:]
        data = self.span(start + 30, nlen + elen + entry["compressed_size"])
        name = data[:nlen].decode("utf-8" if header[2] & 0x800 else "cp437")
        if name != entry["name"]:
            raise FetchError("Local and central ZIP filenames differ")
        compressed = data[nlen + elen:]
        if entry["method"] == 0:
            raw = compressed
        elif entry["method"] == 8:
            inflater = zlib.decompressobj(-15)
            raw = inflater.decompress(compressed, entry["uncompressed_size"] + 1)
            if not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
                raise FetchError("Invalid or excessive compressed data")
        else:
            raise FetchError(f"Unsupported ZIP compression method {entry['method']}")
        if len(raw) != entry["uncompressed_size"] or zlib.crc32(raw) & 0xffffffff != entry["crc32"]:
            raise FetchError("ZIP size or CRC32 validation failed")
        return raw


def validate(raw: bytes, entry: dict) -> dict:
    if len(raw) != entry["uncompressed_size"] or zlib.crc32(raw) & 0xffffffff != entry["crc32"]:
        raise FetchError("Cached image differs from ZIP size/CRC")
    with Image.open(io.BytesIO(raw)) as image:
        info = {"format": image.format, "width": image.width, "height": image.height, "mode": image.mode}
        image.verify()
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
    return {**info, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "crc32": f"{entry['crc32']:08x}", "crc_verified": True, "image_verified": True}


def select_paths(args) -> tuple[list[str], list[int], int]:
    if args.prepared_paths:
        scenes = json.loads(args.prepared_paths.read_text(encoding="utf-8"))
        paths = scenes[args.scene]
    elif args.scene == DEFAULT_SCENE:
        paths = [f"data/images_3D/val/3D_BEV_mark_val/{args.scene}/{args.scene}_3D_with_text.jpg"]
        paths += [f"data/images_2D/val/2D_image_mark_val_64imgs/{args.scene}/{n}.jpg" for n in DEFAULT_FRAME_IDS]
    else:
        raise FetchError("Other scenes require the official --prepared-paths JSON")
    bev = [p for p in paths if p.startswith("data/images_3D/")]
    frames = [p for p in paths if p.startswith("data/images_2D/")]
    if len(bev) != 1 or not frames or args.frames < 1 or args.frames > len(frames):
        raise FetchError("Invalid BEV/frame selection")
    indices = [round(i * (len(frames) - 1) / (args.frames - 1)) for i in range(args.frames)] if args.frames > 1 else [0]
    return bev + [frames[i] for i in indices], indices, len(frames)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", default=DEFAULT_SCENE)
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--prepared-paths", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "data")
    parser.add_argument("--report", type=Path, default=Path(__file__).resolve().parent / "fetch_report.json")
    parser.add_argument("--max-request-mib", type=int, default=4)
    parser.add_argument("--max-total-mib", type=int, default=32)
    parser.add_argument("--source-base", default=SOURCE, choices=[SOURCE,
                        "https://hf-mirror.com/datasets/alexzyqi/GPT4Scene-All"],
                        help="Public dataset origin or mirror; identical ZIP member validation applies")
    args = parser.parse_args()
    if not (1 <= args.max_request_mib <= 8 and 1 <= args.max_total_mib <= 64):
        parser.error("caps must be 1–8 MiB/request and 1–64 MiB total")
    budget = Budget(args.max_request_mib * 1024 * 1024, args.max_total_mib * 1024 * 1024)
    report = {"status": "running", "scene_id": args.scene, "source": SOURCE,
              "download_source": args.source_base,
              "started_at": datetime.now(timezone.utc).isoformat(), "archives": {}, "files": [],
              "limits": {"request_bytes": budget.request_limit, "total_bytes": budget.total_limit},
              "credentials_used": False, "full_archives_downloaded": False}
    try:
        paths, indices, available = select_paths(args)
        report.update({"selection_method": "round(i*(N-1)/(K-1)), original prepared-path order",
                       "available_marked_frames": available, "frame_indices": indices, "selected_paths": paths})
        for label in ("images_3D", "images_2D"):
            archive = RangeArchive(label, budget, args.source_base)
            entries, directory_info = archive.directory()
            report["archives"][label] = {**ARCHIVES[label], **directory_info,
                                          "source_url": archive.url,
                                          "archive_sha256_verified": False}
            # LFS hashes are recorded as provenance; full-archive SHA is not claimed.
            for manifest_path in [p for p in paths if p.startswith(f"data/{label}/")]:
                wanted = manifest_path.removeprefix("data/")
                matches = [e for e in entries if e["name"].removeprefix("./") in (wanted, "data/" + wanted)]
                if len(matches) != 1:
                    raise FetchError(f"Expected one ZIP member for {manifest_path}; found {len(matches)}")
                entry = matches[0]
                relative = PurePosixPath(wanted)
                if relative.is_absolute() or ".." in relative.parts:
                    raise FetchError("Unsafe output path")
                destination = args.output.joinpath(*relative.parts)
                reused = False
                if destination.exists():
                    try:
                        raw = destination.read_bytes()
                        info = validate(raw, entry)
                        reused = True
                    except (FetchError, OSError):
                        raw = archive.extract(entry)
                        info = validate(raw, entry)
                else:
                    raw = archive.extract(entry)
                    info = validate(raw, entry)
                if not reused:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    temporary = destination.with_name(destination.name + ".part")
                    temporary.write_bytes(raw)
                    temporary.replace(destination)
                report["files"].append({"manifest_path": manifest_path, "local_path": str(destination.resolve()),
                                         "archive_member": entry["name"], "reused": reused,
                                         "zip_method": entry["method"], "compressed_size": entry["compressed_size"], **info})
                print(f"Verified {manifest_path} ({info['bytes']} bytes, {info['width']}x{info['height']})", flush=True)
        report["status"] = "success"
    except (FetchError, OSError, ValueError, KeyError, struct.error) as error:
        report["status"] = "failed"
        # Our custom errors omit URLs; do not log external exceptions verbatim.
        report["error"] = str(error) if isinstance(error, FetchError) else f"{type(error).__name__}: local data or verification error"
        print(report["error"], file=sys.stderr)
    finally:
        report.update({"finished_at": datetime.now(timezone.utc).isoformat(),
                       "transfer_bytes": budget.received, "range_requests": budget.requests,
                       "request_count": len(budget.requests)})
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Result: {report['status']}; received {budget.received} bytes; report {args.report}")
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
