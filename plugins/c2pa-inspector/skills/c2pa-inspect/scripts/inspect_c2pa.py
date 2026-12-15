#!/usr/bin/env python3
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""inspect_c2pa.py: Tri-tier C2PA Content Credentials inspector and batch auditor.

Built on Google Credentio data models and C-ABI (ghchinoy/credentio-contributions),
supporting:
  1. `credentialctl` CLI (when installed on PATH; supports trust PEMs on v0.3.1+)
  2. Native `libcredentio_c` C-ABI loaded via Python stdlib `ctypes` (zero pip deps)
  3. Pure-Python container heuristic scanner (reports UNVERIFIED, never SIGNED)
"""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import glob
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import zipfile

# ============================================================================
# 1. Models and Taxonomies
# ============================================================================

CR_STATUS_OK = 0
CR_STATUS_NO_CREDENTIALS = 1
CR_STATUS_INVALID_ARGUMENT = 2
CR_STATUS_IO_ERROR = 3
CR_STATUS_INTERNAL_ERROR = 4
CR_STATUS_UNSUPPORTED_FORMAT = 5

AI_DIGITAL_SOURCE_TYPES = frozenset({
    "trainedalgorithmicmedia",
    "compositewithtrainedalgorithmicmedia",
    "compositesynthetic",
    "algorithmicmedia",
    "trainedalgorithmicdata",
})


class BadgeState(str, Enum):
    SIGNED = "signed"
    UNSIGNED = "unsigned"
    INVALID = "invalid"
    UNVERIFIED = "unverified"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class AssertionKind(str, Enum):
    ACTIONS = "actions"
    INGREDIENT = "ingredient"
    THUMBNAIL = "thumbnail"
    AI_TRAINING_MINING = "ai_training_mining"
    METADATA = "metadata"
    HASH = "hash"
    OTHER = "other"

    @classmethod
    def classify(cls, label: str) -> "AssertionKind":
        lowered = label.lower()
        if "action" in lowered:
            return cls.ACTIONS
        if "ingredient" in lowered:
            return cls.INGREDIENT
        if "thumbnail" in lowered:
            return cls.THUMBNAIL
        if "training-mining" in lowered or "data-mining" in lowered or "ai" in lowered:
            return cls.AI_TRAINING_MINING
        if "hash" in lowered:
            return cls.HASH
        if "metadata" in lowered or "exif" in lowered or "xmp" in lowered:
            return cls.METADATA
        return cls.OTHER


@dataclass
class SignatureInfo:
    issuer: Optional[str] = None
    algorithm: Optional[str] = None
    time: Optional[datetime] = None
    cert_chain_summary: Optional[str] = None


@dataclass
class Assertion:
    label: str
    kind: AssertionKind
    summary: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


@dataclass
class ValidationStatus:
    code: str
    explanation: Optional[str] = None
    url: Optional[str] = None
    severity: Severity = Severity.INFO


@dataclass
class Manifest:
    label: str
    title: Optional[str] = None
    format: Optional[str] = None
    claim_generator: Optional[str] = None
    is_update_manifest: bool = False
    signature: Optional[SignatureInfo] = None
    assertions: List[Assertion] = field(default_factory=list)
    validation_statuses: List[ValidationStatus] = field(default_factory=list)
    ai_provenance: Optional[Dict[str, Any]] = None

    @property
    def overall_validity(self) -> BadgeState:
        if any(s.severity == Severity.ERROR for s in self.validation_statuses):
            return BadgeState.INVALID
        return BadgeState.SIGNED


@dataclass
class ProvenanceReport:
    asset_path: str
    engine_id: str
    engine_name: str
    has_credentials: bool
    badge: BadgeState
    elapsed_seconds: float
    core_seconds: Optional[float] = None
    media_type: Optional[str] = None
    spec_version: Optional[str] = None
    byte_size: int = 0
    active_manifest: Optional[Manifest] = None
    manifest_count: int = 0
    error_message: Optional[str] = None


def is_ai_attributed(manifest: Optional[Manifest]) -> bool:
    """Returns True only for generative/synthetic AI or training-mining declarations.

    Human capture declarations (e.g. IPTC ``digitalCapture``) are explicitly
    excluded so ``--filter ai-only`` and ``ai_attributed_count`` do not
    false-positive on camera photos.
    """
    if not manifest or not manifest.ai_provenance:
        return False
    ai = manifest.ai_provenance
    if "generative_model" in ai or "training_mining" in ai or "prompt" in ai:
        return True
    dst = ai.get("digital_source_type")
    if isinstance(dst, str) and dst.strip():
        tail = dst.rstrip("/").rsplit("/", 1)[-1].lower()
        return tail in AI_DIGITAL_SOURCE_TYPES
    return False


# ============================================================================
# 2. Schema-Resilient Parser (Handles C2PA v1, v2, camelCase, snake_case)
# ============================================================================

def _clean_generator_version(ver: Optional[str]) -> Optional[str]:
    if not ver or not isinstance(ver, str):
        return ver
    parts = ver.split(":")
    if len(parts) == 2 and parts[0] and parts[0] == parts[1]:
        return parts[0]
    return ver


def _parse_single_assertion(
    a_label: str,
    a_data: Any,
    ai_provenance: Dict[str, Any],
) -> Assertion:
    """Parses one assertion entry (shared across v1 dict and v2 list formats)."""
    kind = AssertionKind.classify(a_label)
    summary: Optional[str] = None
    lowered_label = a_label.lower()

    if isinstance(a_data, dict):
        if "actions" in a_data and isinstance(a_data["actions"], list):
            act_names = [
                x.get("action", "") for x in a_data["actions"] if isinstance(x, dict)
            ]
            summary = ", ".join(name for name in act_names if name)
            for x in a_data["actions"]:
                if not isinstance(x, dict):
                    continue
                dst = x.get("digitalSourceType") or x.get("digital_source_type")
                if dst:
                    ai_provenance["digital_source_type"] = dst
        elif "entries" in a_data and isinstance(a_data["entries"], dict):
            entries = a_data["entries"]
            summary = "; ".join(
                f"{k}: {v.get('use', '') if isinstance(v, dict) else v}"
                for k, v in entries.items()
            )
            ai_provenance["training_mining"] = entries
        elif "hash_value" in a_data:
            summary = str(a_data["hash_value"])[:16] + "..."
        elif "model" in a_data and isinstance(a_data["model"], dict):
            model_info = a_data["model"]
            ai_provenance["generative_model"] = model_info
            if "prompt" in a_data:
                ai_provenance["prompt"] = a_data["prompt"]
            summary = f"Model: {model_info.get('name', '')} {model_info.get('version', '')}".strip()

        if "digital_source_type" in lowered_label or "digitalsourcetype" in lowered_label:
            dst_val = (
                a_data.get("type")
                or a_data.get("digitalSourceType")
                or a_data.get("digital_source_type")
            )
            if dst_val:
                ai_provenance["digital_source_type"] = dst_val
                if not summary:
                    summary = str(dst_val).rstrip("/").rsplit("/", 1)[-1]

    return Assertion(
        label=a_label,
        kind=kind,
        summary=summary,
        data=a_data if isinstance(a_data, dict) else None,
    )


def parse_crjson(
    raw_json: Union[str, Dict[str, Any]],
    media_type: Optional[str] = None,
    elapsed_seconds: float = 0.0,
    core_seconds: Optional[float] = None,
    asset_path: str = "",
) -> ProvenanceReport:
    """Parses Credentio-compatible JSON output into a structured ProvenanceReport."""
    try:
        data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception as e:
        return ProvenanceReport(
            asset_path=asset_path,
            engine_id="credentio_parser",
            engine_name="Credentio Parser",
            has_credentials=False,
            badge=BadgeState.INVALID,
            elapsed_seconds=elapsed_seconds,
            error_message=f"JSON parse error: {e}",
        )

    if not isinstance(data, dict):
        return ProvenanceReport(
            asset_path=asset_path,
            engine_id="credentio_parser",
            engine_name="Credentio Parser",
            has_credentials=False,
            badge=BadgeState.INVALID,
            elapsed_seconds=elapsed_seconds,
            error_message="Expected top-level JSON object in crJSON payload",
        )

    manifests_raw = data.get("manifests", [])
    if isinstance(manifests_raw, dict):
        manifests_raw = list(manifests_raw.values())
    val_results = data.get("validation_results", {}) or data.get("validationResults", {})
    if not isinstance(val_results, dict):
        val_results = {}

    spec_version = (
        data.get("spec_version")
        or data.get("specVersion")
        or val_results.get("spec_version")
        or val_results.get("specVersion")
    )
    if not spec_version and isinstance(manifests_raw, list) and manifests_raw:
        first_m = manifests_raw[0] if isinstance(manifests_raw[0], dict) else {}
        first_vr = first_m.get("validationResults") or first_m.get("validation_results") or {}
        first_claim = first_m.get("claim.v2") or first_m.get("claim") or {}
        if isinstance(first_vr, dict):
            spec_version = first_vr.get("specVersion") or first_vr.get("spec_version")
        if not spec_version and isinstance(first_claim, dict):
            spec_version = first_claim.get("specVersion") or first_claim.get("spec_version")
    media_type = media_type or data.get("media_type") or val_results.get("media_type")

    manifest_objs: List[Manifest] = []

    for m in manifests_raw:
        if not isinstance(m, dict):
            continue
        label = m.get("label", "urn:c2pa:manifest")
        fmt = m.get("format")
        is_update_manifest = bool(m.get("is_update_manifest", m.get("isUpdateManifest", False)))

        # Claim resolution: claim, claim.v2, or root level
        claim = m.get("claim", {}) or m.get("claim.v2", {})
        if not isinstance(claim, dict):
            claim = {}
        title = m.get("title") or claim.get("dc:title") or claim.get("title")

        # Generator resolution
        generator = None
        gen_info = claim.get("claim_generator_info") or claim.get("claimGeneratorInfo")
        if isinstance(gen_info, list) and gen_info:
            first_gen = gen_info[0]
            if isinstance(first_gen, dict):
                ver = _clean_generator_version(first_gen.get("version")) or ""
                generator = f"{first_gen.get('name', '')} {ver}".strip()
        elif isinstance(gen_info, dict):
            ver = _clean_generator_version(gen_info.get("version")) or ""
            generator = f"{gen_info.get('name', '')} {ver}".strip()
        if not generator:
            generator = claim.get("claim_generator") or claim.get("claimGenerator")

        # Signature resolution
        sig_info = next(
            (
                cand
                for cand in (
                    claim.get("signature_info"),
                    claim.get("signatureInfo"),
                    m.get("signature_info"),
                    m.get("signatureInfo"),
                    claim.get("signature"),
                    m.get("signature"),
                )
                if isinstance(cand, dict)
            ),
            {},
        )
        issuer = sig_info.get("issuer")
        if isinstance(issuer, dict):
            issuer = issuer.get("CN") or issuer.get("commonName")
        if not issuer and "certificateInfo" in sig_info:
            cert_info = sig_info.get("certificateInfo", {})
            if isinstance(cert_info, dict):
                issuer_obj = cert_info.get("issuer", {})
                issuer = issuer_obj.get("CN") if isinstance(issuer_obj, dict) else str(issuer_obj)
        if not issuer:
            issuer = sig_info.get("common_name") or sig_info.get("commonName")

        algorithm = sig_info.get("alg") or sig_info.get("algorithm")

        signing_time = None
        time_str = sig_info.get("time")
        if not time_str and isinstance(sig_info.get("timeStampInfo"), dict):
            time_str = sig_info["timeStampInfo"].get("timestamp")
        if time_str:
            try:
                signing_time = datetime.fromisoformat(str(time_str).replace("Z", "+00:00"))
            except ValueError:
                pass

        cert_serial = sig_info.get("cert_serial_number") or sig_info.get("serialNumber")
        if not cert_serial and isinstance(sig_info.get("certificateInfo"), dict):
            cert_serial = sig_info["certificateInfo"].get("serialNumber")

        sig_obj = SignatureInfo(
            issuer=issuer,
            algorithm=algorithm,
            time=signing_time,
            cert_chain_summary=cert_serial,
        )

        # Assertions resolution (unified for v1 dict and v2 list formats)
        assertions_list: List[Assertion] = []
        ai_provenance: Dict[str, Any] = {}

        raw_assertions = m.get("assertions", {})
        if isinstance(raw_assertions, dict):
            for a_label, a_data in raw_assertions.items():
                assertions_list.append(_parse_single_assertion(a_label, a_data, ai_provenance))
        elif isinstance(raw_assertions, list):
            for a_entry in raw_assertions:
                if isinstance(a_entry, dict):
                    a_label = a_entry.get("label", "assertion")
                    a_data = a_entry.get("data", {})
                    assertions_list.append(_parse_single_assertion(a_label, a_data, ai_provenance))

        # Validation status resolution
        status_list: List[ValidationStatus] = []
        val_sec = m.get("validation", {})
        statuses_raw = val_sec.get("status", []) if isinstance(val_sec, dict) else []
        for s in statuses_raw:
            if isinstance(s, dict):
                code = s.get("code", "")
                explanation = s.get("explanation")
                lowered_code = code.lower()
                is_err = any(
                    kw in lowered_code
                    for kw in (
                        "not",
                        "invalid",
                        "mismatch",
                        "missing",
                        "untrusted",
                        "unsupported",
                        "malformed",
                        "revoked",
                        "expired",
                        "rejected",
                        "fail",
                        "error",
                    )
                )
                sev = Severity.ERROR if is_err else Severity.INFO
                status_list.append(ValidationStatus(code=code, explanation=explanation, severity=sev))

        # Check v2 validationResults (supports both flat and nested activeManifest layouts)
        v2_results = m.get("validationResults", {}) or val_results
        if isinstance(v2_results, dict):
            vr_sources = [v2_results]
            if isinstance(v2_results.get("activeManifest"), dict):
                vr_sources.append(v2_results["activeManifest"])
            for vr_src in vr_sources:
                for item in vr_src.get("failure", []):
                    if isinstance(item, dict):
                        status_list.append(
                            ValidationStatus(
                                code=item.get("code", ""),
                                explanation=item.get("explanation"),
                                severity=Severity.ERROR,
                            )
                        )
                for item in vr_src.get("success", []):
                    if isinstance(item, dict):
                        status_list.append(
                            ValidationStatus(
                                code=item.get("code", ""),
                                explanation=item.get("explanation"),
                                severity=Severity.INFO,
                            )
                        )
                for item in vr_src.get("informational", []):
                    if isinstance(item, dict):
                        status_list.append(
                            ValidationStatus(
                                code=item.get("code", ""),
                                explanation=item.get("explanation"),
                                severity=Severity.INFO,
                            )
                        )

        manifest_objs.append(
            Manifest(
                label=label,
                title=title,
                format=fmt,
                claim_generator=generator,
                is_update_manifest=is_update_manifest,
                signature=sig_obj,
                assertions=assertions_list,
                validation_statuses=status_list,
                ai_provenance=ai_provenance if ai_provenance else None,
            )
        )

    has_credentials = len(manifest_objs) > 0
    active_m = manifest_objs[0] if manifest_objs else None
    badge = BadgeState.UNSIGNED if not has_credentials else active_m.overall_validity

    return ProvenanceReport(
        asset_path=asset_path,
        engine_id="credentio_parser",
        engine_name="Credentio Parser",
        has_credentials=has_credentials,
        badge=badge,
        elapsed_seconds=elapsed_seconds,
        core_seconds=core_seconds,
        media_type=media_type,
        spec_version=str(spec_version) if spec_version is not None else None,
        active_manifest=active_m,
        manifest_count=len(manifest_objs),
    )


# ============================================================================
# 3. Media Sniffing & Pure-Python Container Heuristic Fallback
# ============================================================================

def sniff_media_type(header: bytes, path: Optional[Path] = None) -> Optional[str]:
    """Sniffs standard MIME types from initial file magic bytes (and OOXML ZIP entries)."""
    if len(header) >= 3 and header[:3] == b"ID3":
        return "audio/mpeg"
    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE6) == 0xE2 and (header[1] & 0x18) != 0x08:
        return "audio/mpeg"
    if len(header) >= 4 and header[:4] == b"fLaC":
        return "audio/flac"
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(header) >= 6 and (header[:6] == b"GIF87a" or header[:6] == b"GIF89a"):
        return "image/gif"
    if len(header) >= 4 and header[:4] == b"%PDF":
        return "application/pdf"
    if len(header) >= 4 and header[:4] in (b"II*\x00", b"MM\x00*"):
        if path is not None and path.suffix.lower() == ".dng":
            return "image/x-adobe-dng"
        return "image/tiff"
    if len(header) >= 4 and header[:4] == b"PK\x03\x04":
        if path is not None:
            try:
                with zipfile.ZipFile(path, "r") as zf:
                    names = zf.namelist()[:512]
                    if any(n.startswith("word/") for n in names):
                        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    if any(n.startswith("ppt/") for n in names):
                        return "application/vnd.openxmlformats-officedocument.presentationml.presentation"
                    if any(n.startswith("xl/") for n in names):
                        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            except Exception:
                pass
        return "application/zip"
    if len(header) >= 12 and header[:4] == b"RIFF":
        form = header[8:12]
        if form == b"WAVE":
            return "audio/wav"
        if form == b"WEBP":
            return "image/webp"
        if form == b"AVI ":
            return "video/x-msvideo"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand in (b"avif", b"avis"):
            return "image/avif"
        if brand in (b"heic", b"heix", b"mif1"):
            return "image/heic"
        if brand == b"M4A ":
            return "audio/mp4"
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    return None


def _jpeg_has_c2pa_app11(data: bytes) -> bool:
    """Walks JPEG segments checking for APP11 (0xFFEB) JUMBF/C2PA boxes."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return False
    pos = 2
    n = len(data)
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            break
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7) or marker == 0x01:
            continue
        if marker == 0xDA:  # Start of Scan (image data follows)
            break
        if pos + 2 > n:
            break
        seg_len = struct.unpack(">H", data[pos:pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            break
        payload = data[pos + 2:pos + seg_len]
        if marker == 0xEB and (b"jumb" in payload or b"c2pa" in payload or payload[:2] == b"JP"):
            return True
        pos += seg_len
    return False


def _png_has_c2pa_chunk(data: bytes) -> bool:
    """Walks PNG chunks checking for caBX, caPt, or caPI C2PA chunks."""
    if len(data) < 8 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    pos = 8
    n = len(data)
    while pos + 12 <= n:
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk_type = data[pos + 4:pos + 8]
        if chunk_type in (b"caBX", b"caPt", b"caPI"):
            return True
        if chunk_type == b"IEND":
            break
        pos += 12 + length
    return False


def _riff_has_c2pa_chunk(data: bytes) -> bool:
    """Walks RIFF (WebP, WAV, AVI) chunks checking for JUMB or C2PA chunks."""
    if len(data) < 12 or data[:4] != b"RIFF":
        return False
    pos = 12
    n = len(data)
    while pos + 8 <= n:
        chunk_id = data[pos:pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if chunk_id in (b"JUMB", b"C2PA", b"jumb", b"c2pa"):
            return True
        step = 8 + chunk_size + (chunk_size & 1)
        if step <= 8:
            break
        pos += step
    return False


def _ooxml_has_c2pa_entry(path: Path) -> Tuple[bool, bytes]:
    """Checks OOXML ZIP entries for embedded C2PA manifest payloads."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                lowered = name.lower()
                if "c2pa" in lowered or lowered.endswith(".jumb"):
                    try:
                        return True, zf.read(name)
                    except Exception:
                        return True, b""
    except Exception:
        pass
    return False, b""


def _detect_container_c2pa(path: Path, media_type: Optional[str], data: bytes) -> Tuple[bool, bytes]:
    """Format-scoped container marker detection (returns `(found, scan_bytes)`)."""
    if path.suffix.lower() == ".c2pa":
        return True, data

    if media_type == "image/jpeg":
        return _jpeg_has_c2pa_app11(data), data

    if media_type == "image/png":
        return _png_has_c2pa_chunk(data), data

    if media_type in ("image/webp", "audio/wav", "video/x-msvideo"):
        return _riff_has_c2pa_chunk(data), data

    if media_type in (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    ):
        return _ooxml_has_c2pa_entry(path)

    if media_type in ("video/mp4", "video/quicktime", "image/avif", "image/heic", "audio/mp4"):
        c2pa_uuid = bytes([
            0xD8, 0xF0, 0x3D, 0xB5, 0x4C, 0x9B, 0x42, 0x63,
            0x8E, 0x54, 0x11, 0x35, 0x1C, 0x7B, 0x73, 0xD9,
        ])
        if c2pa_uuid in data or (b"jumb" in data and b"c2pa" in data):
            return True, data
        return False, data

    if media_type in (
        "application/pdf",
        "image/gif",
        "image/tiff",
        "image/x-adobe-dng",
        "audio/mpeg",
        "audio/flac",
    ):
        if b"jumb" in data and (b"c2pa" in data or b"c2ma" in data or b"c2cs" in data):
            return True, data
        return False, data

    return False, data


def inspect_media_fallback(path: Path, forced_media_type: Optional[str] = None) -> ProvenanceReport:
    """Pure-Python heuristic container scanner (NEVER claims cryptographic SIGNED)."""
    start_time = time.perf_counter()
    file_size = path.stat().st_size

    if path.suffix.lower() == ".json":
        try:
            content = path.read_text(encoding="utf-8")
            report = parse_crjson(
                content,
                media_type=forced_media_type,
                elapsed_seconds=time.perf_counter() - start_time,
                asset_path=str(path.resolve()),
            )
            report.byte_size = file_size
            report.engine_id = "credentio_fixture_parser"
            report.engine_name = "Credentio Manifest Parser"
            return report
        except Exception as e:
            return ProvenanceReport(
                asset_path=str(path.resolve()),
                engine_id="credentio_fixture_parser",
                engine_name="Credentio Manifest Parser",
                has_credentials=False,
                badge=BadgeState.INVALID,
                elapsed_seconds=time.perf_counter() - start_time,
                byte_size=file_size,
                error_message=str(e),
            )

    try:
        with open(path, "rb") as f:
            header = f.read(64)
            media_type = forced_media_type or sniff_media_type(header, path=path)
            f.seek(0)
            data = f.read()
    except Exception as e:
        return ProvenanceReport(
            asset_path=str(path.resolve()),
            engine_id="credentio_fallback",
            engine_name="Credentio Container Heuristic (Unverified)",
            has_credentials=False,
            badge=BadgeState.INVALID,
            elapsed_seconds=time.perf_counter() - start_time,
            byte_size=file_size,
            error_message=f"I/O read failure: {e}",
        )

    has_c2pa, scan_bytes = _detect_container_c2pa(path, media_type, data)
    claim_generator = None
    ai_provenance: Dict[str, Any] = {}

    if has_c2pa:
        if b"trainedAlgorithmicMedia" in scan_bytes:
            ai_provenance["digital_source_type"] = (
                "https://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
            )
        elif b"compositeWithTrainedAlgorithmicMedia" in scan_bytes:
            ai_provenance["digital_source_type"] = (
                "https://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"
            )
        elif b"digitalCapture" in scan_bytes:
            ai_provenance["digital_source_type"] = (
                "https://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture"
            )

        if b"ai_generative_training" in scan_bytes:
            ai_provenance["training_mining"] = {"c2pa.ai_generative_training": {"use": "detected"}}

        for candidate in (
            b"Credentio",
            b"Adobe Photoshop",
            b"Photoshop",
            b"Imagen",
            b"Truepic",
            b"Content Authenticity",
        ):
            if candidate in scan_bytes:
                claim_generator = candidate.decode("utf-8", errors="ignore")
                break

    elapsed = time.perf_counter() - start_time

    if not has_c2pa:
        return ProvenanceReport(
            asset_path=str(path.resolve()),
            engine_id="credentio_fallback",
            engine_name="Credentio Container Heuristic (Unverified)",
            has_credentials=False,
            badge=BadgeState.UNSIGNED,
            elapsed_seconds=elapsed,
            byte_size=file_size,
            media_type=media_type,
            active_manifest=None,
            manifest_count=0,
        )

    manifest = Manifest(
        label="urn:c2pa:container_manifest",
        title=path.stem,
        format=media_type,
        claim_generator=claim_generator or "Credentio Container Heuristic",
        signature=SignatureInfo(issuer="Unverified Embedded Signer"),
        assertions=[],
        ai_provenance=ai_provenance if ai_provenance else None,
        validation_statuses=[
            ValidationStatus(
                code="claimSignature.unverified",
                explanation=(
                    "Embedded C2PA container markers detected via pure-Python heuristic scan; "
                    "signature and byte hashes were NOT cryptographically verified. "
                    "Install credentialctl or run scripts/fetch_native_lib.sh for full verification."
                ),
                severity=Severity.WARNING,
            )
        ],
    )

    return ProvenanceReport(
        asset_path=str(path.resolve()),
        engine_id="credentio_fallback",
        engine_name="Credentio Container Heuristic (Unverified)",
        has_credentials=True,
        badge=BadgeState.UNVERIFIED,
        elapsed_seconds=elapsed,
        byte_size=file_size,
        media_type=media_type,
        active_manifest=manifest,
        manifest_count=1,
    )


# ============================================================================
# 4. Tier 1: credentialctl CLI Engine
# ============================================================================

class CredentialctlInitError(RuntimeError):
    """Raised when credentialctl binary cannot start or load libcredentio_c."""


_credentialctl_trust_support_cache: Dict[str, bool] = {}


def find_credentialctl() -> Optional[str]:
    """Locates the credentialctl binary via CREDENTIALCTL_PATH or PATH."""
    env_bin = os.environ.get("CREDENTIALCTL_PATH")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("credentialctl")


def credentialctl_supports_trust_flags(credentialctl_bin: str) -> bool:
    """Probes whether the installed credentialctl binary supports trust PEM flags (v0.3.1+)."""
    cached = _credentialctl_trust_support_cache.get(credentialctl_bin)
    if cached is not None:
        return cached
    try:
        proc = subprocess.run(
            [credentialctl_bin, "validate", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        help_text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
        supported = "--claim-signer-trust" in help_text and "--tsa-trust" in help_text
    except OSError:
        supported = False
    _credentialctl_trust_support_cache[credentialctl_bin] = supported
    return supported


def inspect_with_credentialctl(
    file_path: Path,
    credentialctl_bin: str,
    media_type: Optional[str] = None,
    skip_trust: bool = True,
    claim_signer_trust_path: Optional[Path] = None,
    tsa_trust_path: Optional[Path] = None,
) -> ProvenanceReport:
    """Validates a single asset via `credentialctl validate --raw`."""
    resolved = file_path.resolve()
    file_size = file_path.stat().st_size

    sniffed_media_type = media_type
    if not sniffed_media_type:
        try:
            with open(file_path, "rb") as f:
                sniffed_media_type = sniff_media_type(f.read(64), path=file_path)
        except Exception:
            sniffed_media_type = None

    cmd = [
        credentialctl_bin,
        "validate",
        str(resolved),
        "--raw",
        f"--skip-trust-checks={'true' if skip_trust else 'false'}",
    ]
    if media_type:
        cmd.extend(["--media-type", media_type])
    if claim_signer_trust_path:
        cmd.extend(["--claim-signer-trust", str(claim_signer_trust_path.resolve())])
    if tsa_trust_path:
        cmd.extend(["--tsa-trust", str(tsa_trust_path.resolve())])

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise CredentialctlInitError(f"Failed to execute credentialctl: {exc}") from exc
    elapsed = time.perf_counter() - t0

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    if proc.returncode != 0:
        lowered_err = stderr.lower()
        init_markers = (
            "validator initialization error",
            "library not loaded",
            "cannot open shared object file",
            "libcredentio_c",
            "exec format error",
        )
        if any(marker in lowered_err for marker in init_markers):
            raise CredentialctlInitError(stderr or f"credentialctl exited with {proc.returncode}")
        return ProvenanceReport(
            asset_path=str(resolved),
            engine_id="credentialctl_cli",
            engine_name="credentialctl (Google Credentio)",
            has_credentials=False,
            badge=BadgeState.INVALID,
            elapsed_seconds=elapsed,
            byte_size=file_size,
            media_type=sniffed_media_type,
            error_message=stderr or f"credentialctl exited with status {proc.returncode}",
        )

    if not stdout:
        return ProvenanceReport(
            asset_path=str(resolved),
            engine_id="credentialctl_cli",
            engine_name="credentialctl (Google Credentio)",
            has_credentials=False,
            badge=BadgeState.UNSIGNED,
            elapsed_seconds=elapsed,
            byte_size=file_size,
            media_type=sniffed_media_type,
        )

    report = parse_crjson(
        stdout,
        media_type=sniffed_media_type,
        elapsed_seconds=elapsed,
        asset_path=str(resolved),
    )
    report.byte_size = file_size
    report.engine_id = "credentialctl_cli"
    report.engine_name = "credentialctl (Google Credentio)"
    return report


# ============================================================================
# 5. Tier 2: Native Google Credentio C-ABI Engine via stdlib ctypes
# ============================================================================

_loaded_ctypes_lib: Optional[Tuple[ctypes.CDLL, str, Optional[str]]] = None


def _candidate_native_lib_paths() -> List[Path]:
    """Builds ordered candidate paths for libcredentio_c.{so,dylib}."""
    script_dir = Path(__file__).resolve().parent
    plugin_root = script_dir.parent.parent.parent
    repo_root = plugin_root.parent.parent

    system = platform.system()
    exts = [".dylib", ".so"] if system == "Darwin" else [".so", ".dylib"]

    candidates: List[Path] = []
    env_path = os.environ.get("CREDENTIO_LIB_PATH")
    if env_path:
        candidates.append(Path(env_path))

    # Plugin-local lib directory (populated by scripts/fetch_native_lib.sh)
    for ext in exts:
        candidates.append(script_dir.parent / "lib" / f"libcredentio_c{ext}")

    # Bundled native lib inside an installed `credentio` Python wheel (without importing cffi)
    try:
        spec = importlib.util.find_spec("credentio")
        if spec and spec.submodule_search_locations:
            for loc in spec.submodule_search_locations:
                for ext in exts:
                    candidates.append(Path(loc) / "lib" / f"libcredentio_c{ext}")
    except Exception:
        pass

    # In-repo checkout paths (when run inside ghchinoy/credentio-contributions)
    for base in (
        repo_root / "native",
        repo_root / "python" / "src" / "credentio" / "lib",
        Path("/opt/homebrew/opt/credentialctl/lib"),
        Path("/usr/local/opt/credentialctl/lib"),
        Path("/home/linuxbrew/.linuxbrew/opt/credentialctl/lib"),
        Path("/usr/local/lib"),
        Path("/opt/homebrew/lib"),
        Path.home() / ".local" / "lib",
    ):
        for ext in exts:
            candidates.append(base / f"libcredentio_c{ext}")

    return candidates


def _configure_ctypes_lib(lib: ctypes.CDLL) -> Optional[str]:
    """Configures C-ABI signatures on a loaded libcredentio_c CDLL handle."""
    lib.cr_validator_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    lib.cr_validator_create.restype = ctypes.c_void_p

    lib.cr_validator_free.argtypes = [ctypes.c_void_p]
    lib.cr_validator_free.restype = None

    lib.cr_validate_file.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int),
    ]
    # Use c_void_p so the raw malloc'd pointer can be passed back to cr_string_free().
    lib.cr_validate_file.restype = ctypes.c_void_p

    lib.cr_last_error.argtypes = [ctypes.c_void_p]
    lib.cr_last_error.restype = ctypes.c_char_p

    lib.cr_last_internal_seconds.argtypes = [ctypes.c_void_p]
    lib.cr_last_internal_seconds.restype = ctypes.c_double

    lib.cr_string_free.argtypes = [ctypes.c_void_p]
    lib.cr_string_free.restype = None

    version_str: Optional[str] = None
    cr_version_fn = getattr(lib, "cr_version", None)
    if cr_version_fn is not None:
        cr_version_fn.argtypes = []
        cr_version_fn.restype = ctypes.c_char_p
        raw_ver = cr_version_fn()
        if raw_ver:
            version_str = raw_ver.decode("utf-8", errors="replace")
    return version_str


def _load_native_lib() -> Optional[Tuple[ctypes.CDLL, str, Optional[str]]]:
    """Locates and loads libcredentio_c via Python stdlib ctypes."""
    global _loaded_ctypes_lib
    if _loaded_ctypes_lib is not None:
        return _loaded_ctypes_lib

    for candidate in _candidate_native_lib_paths():
        if not candidate.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(candidate))
            version_str = _configure_ctypes_lib(lib)
            _loaded_ctypes_lib = (lib, str(candidate), version_str)
            return _loaded_ctypes_lib
        except OSError as exc:
            print(
                f"Warning: Found {candidate} but failed to load via ctypes: {exc}",
                file=sys.stderr,
            )
    return None


class CtypesNativeValidator:
    """Zero-dependency ctypes wrapper over Google Credentio C-ABI (`libcredentio_c`)."""

    def __init__(
        self,
        lib: ctypes.CDLL,
        version_str: Optional[str] = None,
        claim_signer_trust_pem: Optional[str] = None,
        tsa_trust_pem: Optional[str] = None,
        skip_trust_checks: bool = True,
    ):
        self._lib = lib
        self._version = version_str
        c_claim = claim_signer_trust_pem.encode("utf-8") if claim_signer_trust_pem else None
        c_tsa = tsa_trust_pem.encode("utf-8") if tsa_trust_pem else None
        self._ptr = self._lib.cr_validator_create(c_claim, c_tsa, 1 if skip_trust_checks else 0)
        if not self._ptr:
            raise RuntimeError("Failed to initialize native cr_validator")

    @property
    def engine_name(self) -> str:
        if self._version:
            return f"Google Credentio (C-ABI {self._version})"
        return "Google Credentio (C-ABI)"

    def close(self) -> None:
        if self._ptr:
            self._lib.cr_validator_free(self._ptr)
            self._ptr = None

    def __enter__(self) -> "CtypesNativeValidator":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def validate_file(
        self,
        file_path: Path,
        media_type: Optional[str] = None,
    ) -> ProvenanceReport:
        resolved = file_path.resolve()
        file_size = file_path.stat().st_size
        sniffed_media_type = media_type
        if not sniffed_media_type:
            try:
                with open(file_path, "rb") as f:
                    sniffed_media_type = sniff_media_type(f.read(64), path=file_path)
            except Exception:
                sniffed_media_type = None

        out_status = ctypes.c_int(0)
        c_path = str(resolved).encode("utf-8")
        c_media = media_type.encode("utf-8") if media_type else None

        t0 = time.perf_counter()
        raw_ptr = self._lib.cr_validate_file(self._ptr, c_path, c_media, ctypes.byref(out_status))
        elapsed = time.perf_counter() - t0
        core_secs = float(self._lib.cr_last_internal_seconds(self._ptr))
        status = int(out_status.value)

        if status == CR_STATUS_NO_CREDENTIALS:
            if raw_ptr:
                self._lib.cr_string_free(raw_ptr)
            return ProvenanceReport(
                asset_path=str(resolved),
                engine_id="credentio_native_c",
                engine_name=self.engine_name,
                has_credentials=False,
                badge=BadgeState.UNSIGNED,
                elapsed_seconds=elapsed,
                core_seconds=core_secs,
                byte_size=file_size,
                media_type=sniffed_media_type,
            )

        if status != CR_STATUS_OK or not raw_ptr:
            if raw_ptr:
                self._lib.cr_string_free(raw_ptr)
            raw_err = self._lib.cr_last_error(self._ptr)
            err_msg = (
                raw_err.decode("utf-8", errors="replace")
                if raw_err
                else f"Native validator returned status {status}"
            )
            return ProvenanceReport(
                asset_path=str(resolved),
                engine_id="credentio_native_c",
                engine_name=self.engine_name,
                has_credentials=False,
                badge=BadgeState.INVALID,
                elapsed_seconds=elapsed,
                core_seconds=core_secs,
                byte_size=file_size,
                media_type=sniffed_media_type,
                error_message=f"Native error (status {status}): {err_msg}",
            )

        try:
            raw_json = ctypes.string_at(raw_ptr).decode("utf-8")
        finally:
            self._lib.cr_string_free(raw_ptr)

        rep = parse_crjson(
            raw_json,
            media_type=sniffed_media_type,
            elapsed_seconds=elapsed,
            core_seconds=core_secs,
            asset_path=str(resolved),
        )
        rep.byte_size = file_size
        rep.engine_id = "credentio_native_c"
        rep.engine_name = self.engine_name
        return rep


# ============================================================================
# 6. Core Inspection Dispatcher
# ============================================================================

class NativeEngineUnavailableError(RuntimeError):
    """Raised when native verification is required but neither credentialctl nor libcredentio_c is available."""


def inspect_files(
    files: List[Path],
    media_type: Optional[str] = None,
    claim_signer_pem: Optional[str] = None,
    tsa_pem: Optional[str] = None,
    skip_trust: bool = True,
    engine: str = "auto",
    require_native: bool = False,
    claim_signer_trust_path: Optional[Path] = None,
    tsa_trust_path: Optional[Path] = None,
) -> List[ProvenanceReport]:
    """Inspects a batch of assets across the tri-tier engine hierarchy."""
    has_custom_trust = bool(claim_signer_pem or tsa_pem or claim_signer_trust_path or tsa_trust_path)
    credentialctl_bin = find_credentialctl() if engine in ("auto", "credentialctl") else None
    native_loaded = _load_native_lib() if engine in ("auto", "native") else None

    credentialctl_can_trust = bool(
        credentialctl_bin and (not has_custom_trust or credentialctl_supports_trust_flags(credentialctl_bin))
    )

    if engine == "credentialctl":
        if not credentialctl_bin:
            raise NativeEngineUnavailableError(
                "credentialctl binary not found on PATH. "
                "Install with: brew install ghchinoy/tap/credentialctl"
            )
        if has_custom_trust and not credentialctl_can_trust:
            raise NativeEngineUnavailableError(
                "Installed credentialctl does not support --claim-signer-trust or --tsa-trust PEM flags "
                "(requires credentialctl v0.3.1+). Upgrade credentialctl or use --engine native."
            )

    if engine == "native" and not native_loaded:
        raise NativeEngineUnavailableError(
            "Native libcredentio_c shared library not found. "
            "Run scripts/fetch_native_lib.sh or set CREDENTIO_LIB_PATH."
        )

    # Determine whether any binary (non-.json) files need native verification.
    needs_binary_engine = any(p.suffix.lower() != ".json" for p in files)
    use_credentialctl = bool(credentialctl_can_trust and engine in ("auto", "credentialctl"))
    use_native_ctypes = bool(native_loaded and (engine == "native" or (engine == "auto" and not use_credentialctl)))

    if require_native and needs_binary_engine:
        if engine == "fallback" or (not use_credentialctl and not use_native_ctypes):
            raise NativeEngineUnavailableError(
                "Native C2PA verification required (--require-native), but neither credentialctl "
                "nor libcredentio_c is available. Install credentialctl "
                "(brew install ghchinoy/tap/credentialctl) or run scripts/fetch_native_lib.sh."
            )

    if engine == "auto" and has_custom_trust and credentialctl_bin and not credentialctl_can_trust and not native_loaded and needs_binary_engine:
        print(
            "Warning: Installed credentialctl does not support custom trust PEM flags (requires v0.3.1+), "
            "and libcredentio_c was not found.",
            file=sys.stderr,
        )

    # Materialize temporary PEM files if caller supplied raw PEM strings without file paths for credentialctl.
    temp_trust_dir: Optional[tempfile.TemporaryDirectory[str]] = None
    effective_claim_path = claim_signer_trust_path
    effective_tsa_path = tsa_trust_path
    if use_credentialctl and has_custom_trust:
        if (claim_signer_pem and not effective_claim_path) or (tsa_pem and not effective_tsa_path):
            temp_trust_dir = tempfile.TemporaryDirectory(prefix="c2pa-trust-")
            if claim_signer_pem and not effective_claim_path:
                effective_claim_path = Path(temp_trust_dir.name) / "claim_signer_trust.pem"
                effective_claim_path.write_text(claim_signer_pem, encoding="utf-8")
            if tsa_pem and not effective_tsa_path:
                effective_tsa_path = Path(temp_trust_dir.name) / "tsa_trust.pem"
                effective_tsa_path.write_text(tsa_pem, encoding="utf-8")

    # Populate in-memory PEMs if caller supplied paths only and falls through to Tier-2 ctypes.
    effective_claim_pem = claim_signer_pem
    effective_tsa_pem = tsa_pem
    if effective_claim_pem is None and claim_signer_trust_path is not None:
        effective_claim_pem = claim_signer_trust_path.read_text(encoding="utf-8")
    if effective_tsa_pem is None and tsa_trust_path is not None:
        effective_tsa_pem = tsa_trust_path.read_text(encoding="utf-8")

    warned_fallback = False
    reports: List[ProvenanceReport] = []

    native_validator: Optional[CtypesNativeValidator] = None
    try:
        for file_path in files:
            if not file_path.is_file():
                reports.append(
                    ProvenanceReport(
                        asset_path=str(file_path),
                        engine_id="dispatcher",
                        engine_name="Dispatcher",
                        has_credentials=False,
                        badge=BadgeState.INVALID,
                        elapsed_seconds=0.0,
                        error_message=f"File not found: {file_path}",
                    )
                )
                continue

            if file_path.suffix.lower() == ".json":
                reports.append(inspect_media_fallback(file_path, forced_media_type=media_type))
                continue

            # Tier 1: credentialctl CLI
            if use_credentialctl and credentialctl_bin:
                try:
                    reports.append(
                        inspect_with_credentialctl(
                            file_path=file_path,
                            credentialctl_bin=credentialctl_bin,
                            media_type=media_type,
                            skip_trust=skip_trust,
                            claim_signer_trust_path=effective_claim_path,
                            tsa_trust_path=effective_tsa_path,
                        )
                    )
                    continue
                except CredentialctlInitError as exc:
                    if engine == "credentialctl":
                        raise NativeEngineUnavailableError(str(exc)) from exc
                    print(
                        f"Warning: credentialctl failed to initialize ({exc}); "
                        "trying libcredentio_c ctypes engine.",
                        file=sys.stderr,
                    )
                    use_credentialctl = False
                    if native_loaded is None and engine == "auto":
                        native_loaded = _load_native_lib()
                    use_native_ctypes = bool(native_loaded)
                    if require_native and not use_native_ctypes:
                        raise NativeEngineUnavailableError(
                            "credentialctl failed to initialize and libcredentio_c was not found."
                        ) from exc

            # Tier 2: libcredentio_c via stdlib ctypes
            if use_native_ctypes and native_loaded:
                try:
                    if native_validator is None:
                        lib, _lib_path, ver = native_loaded
                        native_validator = CtypesNativeValidator(
                            lib=lib,
                            version_str=ver,
                            claim_signer_trust_pem=effective_claim_pem,
                            tsa_trust_pem=effective_tsa_pem,
                            skip_trust_checks=skip_trust,
                        )
                    reports.append(native_validator.validate_file(file_path, media_type=media_type))
                    continue
                except Exception as exc:
                    if engine == "native" or require_native:
                        raise NativeEngineUnavailableError(
                            f"Native libcredentio_c initialization/validation error: {exc}"
                        ) from exc
                    print(
                        f"Warning: Native libcredentio_c failed ({exc}); "
                        "falling back to unverified pure-Python heuristic scan.",
                        file=sys.stderr,
                    )
                    use_native_ctypes = False

            # Tier 3: Pure-Python heuristic fallback (UNVERIFIED)
            if require_native:
                raise NativeEngineUnavailableError(
                    "Native C2PA verification required (--require-native), "
                    "but no native engine is available."
                )
            if not warned_fallback and engine != "fallback":
                print(
                    "Warning: Neither credentialctl nor libcredentio_c is available; "
                    "running unverified pure-Python container heuristics (badges will report "
                    "UNVERIFIED instead of SIGNED). Install credentialctl "
                    "(brew install ghchinoy/tap/credentialctl) or run scripts/fetch_native_lib.sh.",
                    file=sys.stderr,
                )
                warned_fallback = True
            reports.append(inspect_media_fallback(file_path, forced_media_type=media_type))
    finally:
        if native_validator is not None:
            native_validator.close()
        if temp_trust_dir is not None:
            temp_trust_dir.cleanup()

    return reports


def inspect_file(
    file_path: Path,
    media_type: Optional[str] = None,
    claim_signer_pem: Optional[str] = None,
    tsa_pem: Optional[str] = None,
    skip_trust: bool = True,
    engine: str = "auto",
    require_native: bool = False,
    claim_signer_trust_path: Optional[Path] = None,
    tsa_trust_path: Optional[Path] = None,
) -> ProvenanceReport:
    """Inspects a single asset using the tri-tier engine hierarchy."""
    return inspect_files(
        files=[file_path],
        media_type=media_type,
        claim_signer_pem=claim_signer_pem,
        tsa_pem=tsa_pem,
        skip_trust=skip_trust,
        engine=engine,
        require_native=require_native,
        claim_signer_trust_path=claim_signer_trust_path,
        tsa_trust_path=tsa_trust_path,
    )[0]


# ============================================================================
# 7. Formatting & CLI Presentation
# ============================================================================

def format_asset_detail(report: ProvenanceReport) -> str:
    """Detailed multi-line recap for a single asset."""
    p = Path(report.asset_path)
    size_kb = report.byte_size / 1024.0
    lines = [
        "=" * 68,
        f"  C2PA Provenance Report: {p.name}",
        "=" * 68,
        f"Path:        {report.asset_path}",
        f"Size:        {size_kb:.1f} KB ({report.byte_size} bytes)",
        f"Media Type:  {report.media_type or 'unknown'}",
        f"Engine:      {report.engine_name} ({report.engine_id})",
        f"Status:      {report.badge.value.upper()}",
        f"Credentials: {'Present' if report.has_credentials else 'None'}",
    ]

    if report.active_manifest:
        m = report.active_manifest
        lines.extend([
            f"Manifest:    {m.label}",
            f"Title:       {m.title or '-'}",
            f"Generator:   {m.claim_generator or '-'}",
            f"Issuer:      {m.signature.issuer or '-' if m.signature else '-'}",
            f"Algorithm:   {m.signature.algorithm or '-' if m.signature else '-'}",
            f"Signed Time: {m.signature.time.isoformat() if (m.signature and m.signature.time) else '-'}",
            f"Assertions:  {len(m.assertions)} attached",
        ])

        if m.ai_provenance:
            ai = m.ai_provenance
            lines.append("-" * 68)
            lines.append("  Digital Source & AI Provenance:")
            if "digital_source_type" in ai:
                lines.append(f"  Source Type: {ai['digital_source_type']}")
            if "generative_model" in ai:
                model_str = (
                    f"{ai['generative_model'].get('name', '')} "
                    f"{ai['generative_model'].get('version', '')}"
                ).strip()
                lines.append(f"  Model:       {model_str}")
            if "prompt" in ai:
                lines.append(f"  Prompt:      \"{ai['prompt']}\"")
            if "training_mining" in ai:
                lines.append(f"  Training:    {ai['training_mining']}")

        if m.validation_statuses:
            lines.append("-" * 68)
            lines.append("  Validation Details:")
            for s in m.validation_statuses[:5]:
                expl = f": {s.explanation}" if s.explanation else ""
                lines.append(f"  [{s.severity.value.upper()}] {s.code}{expl}")

    if report.error_message:
        lines.append(f"Error:       {report.error_message}")

    lines.append(f"Elapsed:     {report.elapsed_seconds * 1000.0:.2f} ms")
    lines.append("=" * 68)
    return "\n".join(lines)


def format_batch_table(reports: List[ProvenanceReport]) -> str:
    """Formatted tabular summary for multiple assets."""
    lines = [
        "=" * 102,
        f"{'STATUS':<12} {'ASSET':<26} {'FORMAT':<14} {'GENERATOR':<22} {'AI ATTRIBUTION':<24}",
        "=" * 102,
    ]

    signed_count = 0
    unsigned_count = 0
    unverified_count = 0
    invalid_count = 0
    ai_count = 0

    for r in reports:
        if r.badge == BadgeState.SIGNED:
            signed_count += 1
        elif r.badge == BadgeState.UNSIGNED:
            unsigned_count += 1
        elif r.badge == BadgeState.UNVERIFIED:
            unverified_count += 1
        else:
            invalid_count += 1

        p = Path(r.asset_path)
        name = p.name[:24] + ".." if len(p.name) > 26 else p.name
        fmt = (r.media_type or p.suffix or "-")[:13]
        gen = "-"
        ai_str = "-"

        if r.active_manifest:
            m = r.active_manifest
            if m.claim_generator:
                gen = m.claim_generator[:20] + ".." if len(m.claim_generator) > 22 else m.claim_generator
            if is_ai_attributed(m):
                ai_count += 1
            if m.ai_provenance:
                dst = str(m.ai_provenance.get("digital_source_type", ""))
                if "trainedAlgorithmicMedia" in dst:
                    ai_str = "AI Generated"
                elif "composite" in dst:
                    ai_str = "AI Composited"
                elif "digitalCapture" in dst:
                    ai_str = "Human Capture"
                elif "generative_model" in m.ai_provenance:
                    mod = m.ai_provenance["generative_model"]
                    ai_str = f"Model: {mod.get('name', 'AI')}"
                else:
                    ai_str = "AI Metadata"

        lines.append(f"{r.badge.value.upper():<12} {name:<26} {fmt:<14} {gen:<22} {ai_str:<24}")

    lines.append("=" * 102)
    total = len(reports)
    lines.extend([
        f"Total Scanned: {total}",
        f"  SIGNED:      {signed_count} ({signed_count / max(1, total) * 100:.1f}%)",
        f"  UNVERIFIED:  {unverified_count} ({unverified_count / max(1, total) * 100:.1f}%)",
        f"  UNSIGNED:    {unsigned_count} ({unsigned_count / max(1, total) * 100:.1f}%)",
        f"  INVALID:     {invalid_count} ({invalid_count / max(1, total) * 100:.1f}%)",
        f"  AI ATTR:     {ai_count} ({ai_count / max(1, total) * 100:.1f}%)",
        "=" * 102,
    ])
    return "\n".join(lines)


def to_dict_report(report: ProvenanceReport) -> Dict[str, Any]:
    """Converts a ProvenanceReport to JSON-serializable dictionary."""
    m = report.active_manifest
    return {
        "asset_path": report.asset_path,
        "byte_size": report.byte_size,
        "media_type": report.media_type,
        "engine_id": report.engine_id,
        "engine_name": report.engine_name,
        "has_credentials": report.has_credentials,
        "badge": report.badge.value,
        "spec_version": report.spec_version,
        "elapsed_seconds": report.elapsed_seconds,
        "core_seconds": report.core_seconds,
        "error_message": report.error_message,
        "ai_attributed": is_ai_attributed(m),
        "active_manifest": {
            "label": m.label,
            "title": m.title,
            "claim_generator": m.claim_generator,
            "format": m.format,
            "signature": {
                "issuer": m.signature.issuer,
                "algorithm": m.signature.algorithm,
                "time": m.signature.time.isoformat() if m.signature and m.signature.time else None,
                "cert_serial_number": m.signature.cert_chain_summary,
            } if m.signature else None,
            "ai_provenance": m.ai_provenance,
            "assertions_count": len(m.assertions),
            "validation_statuses_count": len(m.validation_statuses),
            "validation_statuses": [
                {
                    "code": s.code,
                    "explanation": s.explanation,
                    "severity": s.severity.value,
                }
                for s in m.validation_statuses
            ],
        } if m else None,
    }


# ============================================================================
# 8. Main Entry Point
# ============================================================================

def main(args: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="inspect_c2pa.py",
        description="Google Credentio C2PA Content Credentials Inspector & Batch Auditor",
    )
    parser.add_argument("targets", nargs="*", help="File paths, glob patterns, or directories to inspect")
    parser.add_argument("--dir", "-d", type=Path, default=None, help="Directory to inspect")
    parser.add_argument("--recursive", "-r", action="store_true", help="Recursively scan subdirectories")
    parser.add_argument("--json", action="store_true", help="Output machine-readable structured JSON")
    parser.add_argument("--summary-only", action="store_true", help="Output aggregate metrics table only")
    parser.add_argument(
        "--filter",
        choices=["all", "signed", "unsigned", "unverified", "invalid", "ai-only"],
        default="all",
        help="Filter output by status",
    )
    parser.add_argument("--media-type", "-m", type=str, default=None, help="Force explicit media type")
    parser.add_argument("--claim-signer-trust", type=Path, default=None, help="Path to claim signer trust PEM")
    parser.add_argument("--tsa-trust", type=Path, default=None, help="Path to TSA trust PEM")
    parser.add_argument(
        "--skip-trust-checks",
        action="store_true",
        default=True,
        help="Skip trust anchor checks (default when no trust PEM files are supplied)",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "credentialctl", "native", "fallback"],
        default="auto",
        help="Inspection engine: auto (credentialctl -> libcredentio_c -> fallback), credentialctl, native, or fallback",
    )
    parser.add_argument(
        "--require-native",
        action="store_true",
        help="Fail with exit code 3 instead of falling back to unverified pure-Python heuristics",
    )

    parsed = parser.parse_args(args)

    # 1. Collect target files
    candidate_paths: List[Path] = []
    explicit_missing: List[str] = []

    for t in parsed.targets:
        if any(c in t for c in ("*", "?", "[")):
            for match in glob.glob(t, recursive=parsed.recursive):
                p = Path(match)
                if p.is_file():
                    candidate_paths.append(p)
        else:
            p = Path(t)
            if p.is_file():
                candidate_paths.append(p)
            elif p.is_dir():
                pattern = "**/*" if parsed.recursive else "*"
                for child in sorted(p.glob(pattern)):
                    if child.is_file():
                        candidate_paths.append(child)
            else:
                explicit_missing.append(t)

    if explicit_missing:
        for missing in explicit_missing:
            print(f"Error: Path not found: {missing}", file=sys.stderr)
        return 3

    if parsed.dir:
        if not parsed.dir.is_dir():
            print(f"Error: Directory not found: {parsed.dir}", file=sys.stderr)
            return 3
        pattern = "**/*" if parsed.recursive else "*"
        for child in sorted(parsed.dir.glob(pattern)):
            if child.is_file():
                candidate_paths.append(child)

    seen = set()
    files_to_inspect: List[Path] = []
    for p in candidate_paths:
        resolved = str(p.resolve())
        if resolved not in seen:
            seen.add(resolved)
            files_to_inspect.append(p)

    if not files_to_inspect:
        if not parsed.targets and not parsed.dir:
            parser.print_help()
            return 0
        print("Error: No matching files found to inspect.", file=sys.stderr)
        return 3

    # 2. Read trust anchor files if provided
    try:
        claim_pem = parsed.claim_signer_trust.read_text("utf-8") if parsed.claim_signer_trust else None
        tsa_pem = parsed.tsa_trust.read_text("utf-8") if parsed.tsa_trust else None
    except OSError as exc:
        print(f"Error: Failed to read trust PEM file: {exc}", file=sys.stderr)
        return 3
    skip_trust = False if (claim_pem or tsa_pem) else parsed.skip_trust_checks

    # 3. Perform inspections
    try:
        reports = inspect_files(
            files=files_to_inspect,
            media_type=parsed.media_type,
            claim_signer_pem=claim_pem,
            tsa_pem=tsa_pem,
            skip_trust=skip_trust,
            engine=parsed.engine,
            require_native=parsed.require_native,
            claim_signer_trust_path=parsed.claim_signer_trust,
            tsa_trust_path=parsed.tsa_trust,
        )
    except NativeEngineUnavailableError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 3

    # 4. Filter results if requested
    filtered_reports: List[ProvenanceReport] = []
    for r in reports:
        if parsed.filter == "signed" and r.badge != BadgeState.SIGNED:
            continue
        if parsed.filter == "unsigned" and r.badge != BadgeState.UNSIGNED:
            continue
        if parsed.filter == "unverified" and r.badge != BadgeState.UNVERIFIED:
            continue
        if parsed.filter == "invalid" and r.badge != BadgeState.INVALID:
            continue
        if parsed.filter == "ai-only" and not is_ai_attributed(r.active_manifest):
            continue
        filtered_reports.append(r)

    # 5. Emit formatted output
    if parsed.json:
        summary_stats = {
            "total_scanned": len(reports),
            "reported_count": len(filtered_reports),
            "signed_count": sum(1 for r in reports if r.badge == BadgeState.SIGNED),
            "unverified_count": sum(1 for r in reports if r.badge == BadgeState.UNVERIFIED),
            "unsigned_count": sum(1 for r in reports if r.badge == BadgeState.UNSIGNED),
            "invalid_count": sum(1 for r in reports if r.badge == BadgeState.INVALID),
            "ai_attributed_count": sum(1 for r in reports if is_ai_attributed(r.active_manifest)),
        }
        output_payload = {
            "summary": summary_stats,
            "assets": [to_dict_report(r) for r in filtered_reports],
        }
        print(json.dumps(output_payload, indent=2))
    elif len(reports) == 1 and not parsed.summary_only and parsed.filter == "all":
        print(format_asset_detail(reports[0]))
    else:
        print(format_batch_table(filtered_reports))

    # 6. Exit code semantics
    if any(r.badge == BadgeState.INVALID for r in reports):
        return 2
    if len(reports) == 1 and not parsed.dir and parsed.filter == "all":
        if reports[0].badge in (BadgeState.UNSIGNED, BadgeState.UNVERIFIED):
            return 1
    if parsed.filter == "signed" and any(r.badge != BadgeState.SIGNED for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
