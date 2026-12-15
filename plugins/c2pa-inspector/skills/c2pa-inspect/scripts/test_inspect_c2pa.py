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

"""Unit tests for inspect_c2pa.py (stdlib unittest, zero external deps)."""

from __future__ import annotations

import ctypes
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_c2pa  # noqa: E402

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


def _make_png(chunks: list[tuple[bytes, bytes]]) -> bytes:
    """Builds a minimal PNG byte stream with custom chunk types."""
    out = bytearray(b"\x89PNG\r\n\x1a\n")
    for ctype, payload in chunks:
        out.extend(struct.pack(">I", len(payload)))
        out.extend(ctype)
        out.extend(payload)
        out.extend(b"\x00\x00\x00\x00")  # dummy CRC
    out.extend(struct.pack(">I", 0) + b"IEND" + b"\x00\x00\x00\x00")
    return bytes(out)


def _make_jpeg(segments: list[tuple[int, bytes]]) -> bytes:
    """Builds a minimal JPEG byte stream with custom marker segments."""
    out = bytearray(b"\xff\xd8")
    for marker, payload in segments:
        out.extend(bytes([0xFF, marker]))
        out.extend(struct.pack(">H", len(payload) + 2))
        out.extend(payload)
    out.extend(b"\xff\xd9")
    return bytes(out)


def _make_riff(form: bytes, chunks: list[tuple[bytes, bytes]]) -> bytes:
    """Builds a minimal RIFF container (WebP/WAV/AVI)."""
    body = bytearray(form)
    for cid, payload in chunks:
        body.extend(cid)
        body.extend(struct.pack("<I", len(payload)))
        body.extend(payload)
        if len(payload) & 1:
            body.append(0)
    return b"RIFF" + struct.pack("<I", len(body)) + bytes(body)


class ParseCrJsonAndAiAttributionTests(unittest.TestCase):
    def test_bundled_fixtures_ai_attribution_excludes_digital_capture(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = inspect_c2pa.main(["--dir", str(ASSETS_DIR), "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["summary"]["total_scanned"], 3)
        self.assertEqual(payload["summary"]["signed_count"], 3)
        # Only sample_ai_manifest.json is AI-attributed; sample_crjson_v2.json is digitalCapture.
        self.assertEqual(payload["summary"]["ai_attributed_count"], 1)

        by_name = {Path(a["asset_path"]).name: a for a in payload["assets"]}
        self.assertTrue(by_name["sample_ai_manifest.json"]["ai_attributed"])
        self.assertFalse(by_name["sample_crjson_v2.json"]["ai_attributed"])
        self.assertFalse(by_name["sample_crjson_v1.json"]["ai_attributed"])

    def test_filter_ai_only_excludes_human_capture(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = inspect_c2pa.main(["--dir", str(ASSETS_DIR), "--filter", "ai-only", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        names = [Path(a["asset_path"]).name for a in payload["assets"]]
        self.assertEqual(names, ["sample_ai_manifest.json"])

    def test_v2_list_assertions_extract_generative_and_digital_source_type(self) -> None:
        v2_doc = {
            "specVersion": "2.2",
            "manifests": [
                {
                    "label": "urn:uuid:v2-ai",
                    "claim.v2": {"claim_generator_info": [{"name": "GenTool", "version": "2.0"}]},
                    "assertions": [
                        {
                            "label": "c2pa.generative",
                            "data": {
                                "model": {"name": "Imagen", "version": "4.0"},
                                "prompt": "Alpine ridge at dusk",
                            },
                        },
                        {
                            "label": "c2pa.digital_source_type",
                            "data": {
                                "digitalSourceType": (
                                    "https://cv.iptc.org/newscodes/digitalsourcetype/"
                                    "trainedAlgorithmicMedia"
                                )
                            },
                        },
                    ],
                    "validationResults": {
                        "success": [{"code": "claimSignature.validated"}],
                    },
                }
            ],
        }
        rep = inspect_c2pa.parse_crjson(v2_doc)
        self.assertEqual(rep.badge, inspect_c2pa.BadgeState.SIGNED)
        self.assertEqual(rep.spec_version, "2.2")
        self.assertIsNotNone(rep.active_manifest)
        self.assertTrue(inspect_c2pa.is_ai_attributed(rep.active_manifest))
        ai = rep.active_manifest.ai_provenance
        self.assertEqual(ai["generative_model"], {"name": "Imagen", "version": "4.0"})
        self.assertEqual(ai["prompt"], "Alpine ridge at dusk")
        self.assertIn("trainedAlgorithmicMedia", ai["digital_source_type"])

    def test_nested_active_manifest_validation_results_and_generator_dedup(self) -> None:
        c2pa_25_doc = {
            "manifests": [
                {
                    "label": "urn:c2pa:pqc-2-5-manifest",
                    "claim.v2": {
                        "dc:title": "Post-Quantum Signed Audio",
                        "specVersion": "2.5.0",
                        "claim_generator_info": {
                            "name": "Google C2PA Core Generator Library",
                            "version": "969395858:969395858",
                        },
                    },
                    "signature": {
                        "algorithm": "ML-DSA-65",
                        "certificateInfo": {"issuer": {"CN": "Google PQC Test CA"}},
                    },
                    "validationResults": {
                        "specVersion": "2.5.0",
                        "activeManifest": {
                            "failure": [
                                {"code": "assertion.dataHash.mismatch", "explanation": "Tampered"}
                            ]
                        },
                    },
                }
            ]
        }
        rep = inspect_c2pa.parse_crjson(c2pa_25_doc, media_type="audio/wav")
        self.assertEqual(rep.spec_version, "2.5.0")
        self.assertEqual(rep.badge, inspect_c2pa.BadgeState.INVALID)
        self.assertIsNotNone(rep.active_manifest)
        self.assertEqual(
            rep.active_manifest.claim_generator,
            "Google C2PA Core Generator Library 969395858",
        )
        self.assertEqual(len(rep.active_manifest.validation_statuses), 1)
        self.assertEqual(
            rep.active_manifest.validation_statuses[0].code,
            "assertion.dataHash.mismatch",
        )


class FallbackHeuristicTests(unittest.TestCase):
    def test_fallback_reports_unverified_never_signed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            png_path = Path(tmp) / "cabx.png"
            png_path.write_bytes(_make_png([(b"caBX", b"jumb...trainedAlgorithmicMedia...Credentio")]))

            rep = inspect_c2pa.inspect_media_fallback(png_path)
            self.assertEqual(rep.media_type, "image/png")
            self.assertTrue(rep.has_credentials)
            self.assertEqual(rep.badge, inspect_c2pa.BadgeState.UNVERIFIED)
            self.assertEqual(rep.active_manifest.validation_statuses[0].code, "claimSignature.unverified")
            self.assertEqual(rep.active_manifest.validation_statuses[0].severity, inspect_c2pa.Severity.WARNING)
            self.assertTrue(inspect_c2pa.is_ai_attributed(rep.active_manifest))

    def test_fallback_avoids_false_positive_on_plain_c2pa_text_in_jpeg_and_png(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # JPEG with COM comment mentioning "c2pa" (NOT an APP11 JUMBF segment)
            jpg_path = Path(tmp) / "plain.jpg"
            jpg_path.write_bytes(_make_jpeg([(0xFE, b"This comment mentions c2pa")]))
            rep_jpg = inspect_c2pa.inspect_media_fallback(jpg_path)
            self.assertEqual(rep_jpg.badge, inspect_c2pa.BadgeState.UNSIGNED)
            self.assertFalse(rep_jpg.has_credentials)

            # PNG with tEXt chunk mentioning "c2pa" (NOT caBX/caPt/caPI)
            png_path = Path(tmp) / "plain.png"
            png_path.write_bytes(_make_png([(b"tEXt", b"Comment\x00discusses c2pa")]))
            rep_png = inspect_c2pa.inspect_media_fallback(png_path)
            self.assertEqual(rep_png.badge, inspect_c2pa.BadgeState.UNSIGNED)

    def test_fallback_detects_jpeg_app11_riff_and_ooxml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jpg_path = Path(tmp) / "signed.jpg"
            jpg_path.write_bytes(_make_jpeg([(0xEB, b"JP\x00\x00jumbc2pa")]))
            self.assertEqual(
                inspect_c2pa.inspect_media_fallback(jpg_path).badge,
                inspect_c2pa.BadgeState.UNVERIFIED,
            )

            webp_path = Path(tmp) / "signed.webp"
            webp_path.write_bytes(_make_riff(b"WEBP", [(b"C2PA", b"jumb")]))
            self.assertEqual(
                inspect_c2pa.inspect_media_fallback(webp_path).badge,
                inspect_c2pa.BadgeState.UNVERIFIED,
            )

            docx_path = Path(tmp) / "signed.docx"
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", "<w:document/>")
                zf.writestr("c2pa/manifest.c2pa", b"Credentio")
            rep_docx = inspect_c2pa.inspect_media_fallback(docx_path)
            self.assertEqual(
                rep_docx.media_type,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
            self.assertEqual(rep_docx.badge, inspect_c2pa.BadgeState.UNVERIFIED)

    def test_require_native_exits_3_when_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "test.png"
            img.write_bytes(_make_png([]))
            err_buf = io.StringIO()
            with (
                mock.patch.object(inspect_c2pa, "find_credentialctl", return_value=None),
                mock.patch.object(inspect_c2pa, "_load_native_lib", return_value=None),
                mock.patch("sys.stderr", err_buf),
            ):
                rc = inspect_c2pa.main(["--require-native", str(img)])
            self.assertEqual(rc, 3)
            self.assertIn("Native C2PA verification required", err_buf.getvalue())

    def test_filter_signed_fails_on_unverified_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "cabx.png"
            img.write_bytes(_make_png([(b"caBX", b"jumb")]))
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with (
                mock.patch.object(inspect_c2pa, "find_credentialctl", return_value=None),
                mock.patch.object(inspect_c2pa, "_load_native_lib", return_value=None),
                mock.patch("sys.stdout", out_buf),
                mock.patch("sys.stderr", err_buf),
            ):
                rc = inspect_c2pa.main(["--dir", tmp, "--filter", "signed", "--json"])
            self.assertEqual(rc, 1)
            payload = json.loads(out_buf.getvalue())
            self.assertEqual(payload["summary"]["signed_count"], 0)
            self.assertEqual(payload["summary"]["unverified_count"], 1)


class CredentialctlEngineTests(unittest.TestCase):
    def test_credentialctl_signed_unsigned_and_error(self) -> None:
        sample_v1 = (ASSETS_DIR / "sample_crjson_v1.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "sample.jpg"
            img.write_bytes(_make_jpeg([]))

            # 1. Signed response via --raw
            ok_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=sample_v1, stderr="")
            with mock.patch("subprocess.run", return_value=ok_proc) as run_mock:
                rep = inspect_c2pa.inspect_with_credentialctl(img, "/usr/local/bin/credentialctl")
            self.assertEqual(rep.badge, inspect_c2pa.BadgeState.SIGNED)
            self.assertEqual(rep.engine_id, "credentialctl_cli")
            self.assertEqual(rep.media_type, "image/jpeg")
            called_cmd = run_mock.call_args[0][0]
            self.assertIn("--raw", called_cmd)
            self.assertIn("--skip-trust-checks=true", called_cmd)

            # 2. Unsigned response (empty stdout, rc 0)
            empty_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
            with mock.patch("subprocess.run", return_value=empty_proc):
                rep_u = inspect_c2pa.inspect_with_credentialctl(img, "/usr/local/bin/credentialctl")
            self.assertEqual(rep_u.badge, inspect_c2pa.BadgeState.UNSIGNED)
            self.assertFalse(rep_u.has_credentials)

            # 3. Non-init validation error -> INVALID
            err_proc = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="validation execution failed: corrupt box"
            )
            with mock.patch("subprocess.run", return_value=err_proc):
                rep_e = inspect_c2pa.inspect_with_credentialctl(img, "/usr/local/bin/credentialctl")
            self.assertEqual(rep_e.badge, inspect_c2pa.BadgeState.INVALID)
            self.assertIn("corrupt box", rep_e.error_message)

            # 4. Init error raises CredentialctlInitError so auto mode can fall through
            init_proc = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="dyld: Library not loaded: libcredentio_c.dylib"
            )
            with mock.patch("subprocess.run", return_value=init_proc):
                with self.assertRaises(inspect_c2pa.CredentialctlInitError):
                    inspect_c2pa.inspect_with_credentialctl(img, "/usr/local/bin/credentialctl")

    def test_custom_trust_pems_supported_on_credentialctl_v031_plus(self) -> None:
        sample_v1 = (ASSETS_DIR / "sample_crjson_v1.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "sample.jpg"
            img.write_bytes(_make_jpeg([]))
            ca_pem = Path(tmp) / "root_ca.pem"
            ca_pem.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")

            inspect_c2pa._credentialctl_trust_support_cache.clear()
            help_proc = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="Flags:\n  --claim-signer-trust string\n  --tsa-trust string\n", stderr=""
            )
            ok_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=sample_v1, stderr="")
            with (
                mock.patch.object(inspect_c2pa, "find_credentialctl", return_value="/usr/local/bin/credentialctl"),
                mock.patch("subprocess.run", side_effect=[help_proc, ok_proc]) as run_mock,
            ):
                reports = inspect_c2pa.inspect_files(
                    [img],
                    claim_signer_trust_path=ca_pem,
                    tsa_trust_path=ca_pem,
                    skip_trust=False,
                    engine="credentialctl",
                )
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0].badge, inspect_c2pa.BadgeState.SIGNED)
            self.assertEqual(reports[0].engine_id, "credentialctl_cli")
            validate_cmd = run_mock.call_args_list[1][0][0]
            self.assertIn("--claim-signer-trust", validate_cmd)
            self.assertIn("--tsa-trust", validate_cmd)
            self.assertIn("--skip-trust-checks=false", validate_cmd)

    def test_custom_trust_pems_rejected_when_legacy_credentialctl_forced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "sample.jpg"
            img.write_bytes(_make_jpeg([]))
            inspect_c2pa._credentialctl_trust_support_cache.clear()
            legacy_help = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="Flags:\n  --skip-trust-checks\n", stderr=""
            )
            with (
                mock.patch.object(inspect_c2pa, "find_credentialctl", return_value="/usr/local/bin/credentialctl"),
                mock.patch("subprocess.run", return_value=legacy_help),
            ):
                with self.assertRaises(inspect_c2pa.NativeEngineUnavailableError):
                    inspect_c2pa.inspect_files(
                        [img],
                        claim_signer_pem="-----BEGIN CERTIFICATE-----\n...",
                        skip_trust=False,
                        engine="credentialctl",
                    )

    def test_custom_trust_pems_fall_back_to_native_on_legacy_credentialctl_in_auto_mode(self) -> None:
        sample_v1 = (ASSETS_DIR / "sample_crjson_v1.json").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "sample.jpg"
            img.write_bytes(_make_jpeg([]))
            inspect_c2pa._credentialctl_trust_support_cache.clear()
            legacy_help = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="Flags:\n  --skip-trust-checks\n", stderr=""
            )
            fake_lib, _buf, _freed = CtypesNativeValidatorTests()._make_fake_lib(
                inspect_c2pa.CR_STATUS_OK, sample_v1
            )
            with (
                mock.patch.object(inspect_c2pa, "find_credentialctl", return_value="/usr/local/bin/credentialctl"),
                mock.patch("subprocess.run", return_value=legacy_help),
                mock.patch.object(inspect_c2pa, "_load_native_lib", return_value=(fake_lib, "/fake/lib.so", "0.3.1")),
            ):
                reports = inspect_c2pa.inspect_files(
                    [img],
                    claim_signer_pem="-----BEGIN CERTIFICATE-----\n...",
                    skip_trust=False,
                    engine="auto",
                )
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0].engine_id, "credentio_native_c")
            self.assertEqual(reports[0].badge, inspect_c2pa.BadgeState.SIGNED)


class CtypesNativeValidatorTests(unittest.TestCase):
    def _make_fake_lib(self, status_code: int, payload: bytes | None, last_error: bytes = b""):
        freed_ptrs: list[int] = []
        buf = ctypes.create_string_buffer(payload) if payload is not None else None
        buf_addr = ctypes.addressof(buf) if buf is not None else None

        class FakeLib:
            def cr_validator_create(self, _c, _t, _skip):
                return 0x1234

            def cr_validator_free(self, _ptr):
                return None

            def cr_validate_file(self, _ptr, _path, _mt, out_status_ptr):
                ctypes.cast(out_status_ptr, ctypes.POINTER(ctypes.c_int))[0] = status_code
                return buf_addr

            def cr_last_error(self, _ptr):
                return last_error

            def cr_last_internal_seconds(self, _ptr):
                return 0.0025

            def cr_string_free(self, ptr):
                freed_ptrs.append(ptr)

        return FakeLib(), buf, freed_ptrs

    def test_native_ok_no_credentials_and_error_statuses(self) -> None:
        sample_v1 = (ASSETS_DIR / "sample_crjson_v1.json").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "sample.jpg"
            img.write_bytes(_make_jpeg([]))

            # 1. CR_STATUS_OK (0) -> SIGNED + frees C string pointer
            lib_ok, _buf_ok, freed_ok = self._make_fake_lib(inspect_c2pa.CR_STATUS_OK, sample_v1)
            with inspect_c2pa.CtypesNativeValidator(lib_ok, version_str="0.3.0-credentio-c") as v:
                rep_ok = v.validate_file(img)
            self.assertEqual(rep_ok.badge, inspect_c2pa.BadgeState.SIGNED)
            self.assertEqual(rep_ok.engine_id, "credentio_native_c")
            self.assertIn("0.3.0-credentio-c", rep_ok.engine_name)
            self.assertEqual(len(freed_ok), 1)

            # 2. CR_STATUS_NO_CREDENTIALS (1) -> UNSIGNED
            lib_none, _buf_none, _ = self._make_fake_lib(inspect_c2pa.CR_STATUS_NO_CREDENTIALS, None)
            with inspect_c2pa.CtypesNativeValidator(lib_none) as v:
                rep_none = v.validate_file(img)
            self.assertEqual(rep_none.badge, inspect_c2pa.BadgeState.UNSIGNED)
            self.assertFalse(rep_none.has_credentials)

            # 3. CR_STATUS_IO_ERROR (3) / CR_STATUS_INTERNAL_ERROR (4) -> INVALID (never UNSIGNED!)
            for code in (
                inspect_c2pa.CR_STATUS_INVALID_ARGUMENT,
                inspect_c2pa.CR_STATUS_IO_ERROR,
                inspect_c2pa.CR_STATUS_INTERNAL_ERROR,
                inspect_c2pa.CR_STATUS_UNSUPPORTED_FORMAT,
            ):
                lib_err, _buf_err, _ = self._make_fake_lib(code, None, last_error=b"synthetic native failure")
                with inspect_c2pa.CtypesNativeValidator(lib_err) as v:
                    rep_err = v.validate_file(img)
                self.assertEqual(rep_err.badge, inspect_c2pa.BadgeState.INVALID)
                self.assertIn(f"status {code}", rep_err.error_message)
                self.assertIn("synthetic native failure", rep_err.error_message)


if __name__ == "__main__":
    unittest.main()
