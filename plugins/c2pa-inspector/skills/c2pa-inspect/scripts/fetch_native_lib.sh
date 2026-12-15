#!/usr/bin/env bash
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
#
# fetch_native_lib.sh: Fetches precompiled libcredentio_c binary from
# ghchinoy/credentio-contributions GitHub Releases into the plugin directory
# for native C-ABI cryptographic validation without Bazel or pip dependencies.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${SCRIPT_DIR}/../lib"

VERSION="${1:-0.3.1}"
VERSION="${VERSION#v}"

REPO="ghchinoy/credentio-contributions"
BASE_URL="https://github.com/${REPO}/releases/download/v${VERSION}"

OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH="$(uname -m)"

case "${ARCH}" in
  x86_64|amd64)
    ARCH_NAME="amd64"
    ;;
  arm64|aarch64)
    ARCH_NAME="arm64"
    ;;
  *)
    echo "ERROR: Unsupported architecture: ${ARCH}" >&2
    exit 1
    ;;
esac

case "${OS}" in
  darwin)
    EXT="dylib"
    PLATFORM="darwin-${ARCH_NAME}"
    ;;
  linux)
    EXT="so"
    PLATFORM="linux-${ARCH_NAME}"
    ;;
  *)
    echo "ERROR: Unsupported OS: ${OS}" >&2
    exit 1
    ;;
esac

# Verify prebuilt platform availability (credentio-contributions currently publishes
# linux-amd64 and darwin-arm64 shared libraries).
case "${PLATFORM}" in
  linux-amd64|darwin-arm64)
    ;;
  *)
    echo "ERROR: No prebuilt libcredentio_c release asset is published for ${PLATFORM} (v${VERSION})." >&2
    echo "Supported prebuilt platforms: linux-amd64, darwin-arm64." >&2
    echo "Build from source via https://github.com/${REPO} (./scripts/build-shared-lib.sh)" >&2
    echo "or set CREDENTIO_LIB_PATH to a locally compiled libcredentio_c.${EXT}." >&2
    exit 1
    ;;
esac

TARGET_LIB="libcredentio_c.${EXT}"
ASSET_NAME="libcredentio_c-${PLATFORM}.${EXT}"
DOWNLOAD_URL="${BASE_URL}/${ASSET_NAME}"

echo "=== Fetching prebuilt ${TARGET_LIB} for ${PLATFORM} (v${VERSION}) ==="
mkdir -p "${TARGET_DIR}"

TMP_BASE="${TMPDIR:-/tmp}"
mkdir -p "${TMP_BASE}"
TMP_FILE="$(mktemp "${TMP_BASE%/}/credentio-plugin-lib.XXXXXX")"
TMP_SHA="$(mktemp "${TMP_BASE%/}/credentio-plugin-sha.XXXXXX")"
trap 'rm -f "${TMP_FILE}" "${TMP_SHA}"' EXIT

if ! curl -fL --progress-bar -o "${TMP_FILE}" "${DOWNLOAD_URL}"; then
  echo "ERROR: Failed to download ${ASSET_NAME} from release v${VERSION}." >&2
  echo "Check available assets at: https://github.com/${REPO}/releases/tag/v${VERSION}" >&2
  exit 1
fi
echo "==> Download completed successfully."

# Optional SHA-256 verification: honor CREDENTIO_LIB_SHA256 if set, or verify against
# a companion .sha256 release asset when published.
EXPECTED_SHA="${CREDENTIO_LIB_SHA256:-}"
if [[ -z "${EXPECTED_SHA}" ]]; then
  if curl -fsSL -o "${TMP_SHA}" "${DOWNLOAD_URL}.sha256" 2>/dev/null; then
    EXPECTED_SHA="$(awk '{print $1}' "${TMP_SHA}")"
  fi
fi

if [[ -n "${EXPECTED_SHA}" ]]; then
  if command -v sha256sum >/dev/null 2>&1; then
    ACTUAL_SHA="$(sha256sum "${TMP_FILE}" | awk '{print $1}')"
  elif command -v shasum >/dev/null 2>&1; then
    ACTUAL_SHA="$(shasum -a 256 "${TMP_FILE}" | awk '{print $1}')"
  else
    echo "WARNING: Neither sha256sum nor shasum found; skipping SHA-256 verification." >&2
    ACTUAL_SHA=""
  fi
  if [[ -n "${ACTUAL_SHA}" ]]; then
    if [[ "${ACTUAL_SHA}" != "${EXPECTED_SHA}" ]]; then
      echo "ERROR: SHA-256 mismatch for ${ASSET_NAME}!" >&2
      echo "  Expected: ${EXPECTED_SHA}" >&2
      echo "  Actual:   ${ACTUAL_SHA}" >&2
      exit 1
    fi
    echo "==> SHA-256 verified: ${ACTUAL_SHA}"
  fi
else
  echo "==> Note: No .sha256 asset published for v${VERSION}; set CREDENTIO_LIB_SHA256 to enforce checksum verification."
fi

cp -f "${TMP_FILE}" "${TARGET_DIR}/${TARGET_LIB}"
chmod 755 "${TARGET_DIR}/${TARGET_LIB}"

echo "SUCCESS: Installed ${TARGET_LIB} into ${TARGET_DIR}/${TARGET_LIB}"
