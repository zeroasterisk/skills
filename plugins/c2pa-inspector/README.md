# C2PA Inspector Plugin (`c2pa-inspector`)

An [Agent Plugins v1.0.0](https://github.com/agentplugins/agent-plugins-spec) package providing C2PA (Coalition for Content Provenance and Authenticity) Content Credentials inspection, cryptographic verification, and batch auditing for AI agents and developers.

> **Disclaimer:** This project is an open-source community contribution and is not an officially supported Google product.

---

## Overview

The `c2pa-inspector` plugin enables autonomous agents and command-line developers to inspect media assets (images, videos, audio, and documents) for embedded C2PA provenance metadata. Built on [Google Credentio](https://mediaprovenance.googlesource.com/credentio/) via [`ghchinoy/credentio-contributions`](https://github.com/ghchinoy/credentio-contributions) and [`ghchinoy/credentialctl`](https://github.com/ghchinoy/credentialctl), it audits cryptographic assertions, claim generators, signing certificates, and AI generation or training flags.

### Key Capabilities

- **Single and Multi-Asset Auditing:** Inspect single files, explicit lists of paths, or entire directory trees recursively.
- **Tri-Tier Engine Cascade:**
  1. **`credentialctl` CLI (`v0.3.0+`):** Runs automatically when installed on `PATH`, passes `--claim-signer-trust` and `--tsa-trust` PEM flags directly on `credentialctl v0.3.1+`, and unlocks local PKI generation (`keygen`) and in-process C2PA `sign`.
  2. **Native Google Credentio C-ABI (`libcredentio_c` `v0.3.0+`) via Python stdlib `ctypes`:** Requires zero pip dependencies and performs full cryptographic validation (C2PA 2.2/2.4/2.5, RSA/ECDSA/EdDSA, post-quantum `ML-DSA-44/65/87`, and custom PEM trust anchors).
  3. **Pure-Python Heuristic Fallback:** Performs format-scoped container inspection (JPEG APP11, PNG `caBX`/`caPt`/`caPI`, RIFF `JUMB`/`C2PA`, ISOBMFF UUID, and OOXML ZIP entries), reports **`UNVERIFIED`** instead of `SIGNED`, and supports `--require-native` to refuse fallback in CI and security workflows.
- **AI Provenance and Training Consent:** Detects generative AI attribution (`trainedAlgorithmicMedia`, `compositeWithTrainedAlgorithmicMedia`), generative model prompts and metadata, and training/mining restrictions (`c2pa.ai_generative_training`, `cawg.data_mining`) while excluding human `digitalCapture` from `--filter ai-only`.
- **Agent-Ready JSON:** Generates structured JSON output optimized for tool-calling agents and automated evaluation pipelines.
- **Specification Conformance:** Conforms to the Agent Plugins v1.0.0 Specification and Agent Skills Specification.

---

## Plugin Structure

```text
c2pa-inspector/
├── plugin.json               # Agent Plugins v1.0.0 manifest
├── LICENSE                   # Apache 2.0 license
├── README.md                 # Documentation and usage guide
└── skills/
    └── c2pa-inspect/         # Core inspection skill
        ├── SKILL.md          # Skill definition and agent instructions
        ├── scripts/
        │   ├── inspect_c2pa.py       # Tri-tier CLI and batch inspector
        │   ├── fetch_native_lib.sh   # Prebuilt libcredentio_c binary fetcher
        │   └── test_inspect_c2pa.py  # Stdlib unittest suite
        ├── references/
        │   ├── c2pa-spec-guide.md    # C2PA assertions, schemas, and taxonomies
        │   ├── badge-states.md       # Validation criteria and status semantics
        │   └── ai-provenance.md      # AI attribution and training-mining guide
        └── assets/
            ├── sample_crjson_v1.json # C2PA v1 sample manifest fixture
            ├── sample_crjson_v2.json # C2PA v2 sample manifest fixture
            └── sample_ai_manifest.json # AI provenance metadata fixture
```

---

## Quick Start

### 0. Enable Native Cryptographic Verification (Recommended)

Install `credentialctl` via Homebrew (macOS/Linux):

```bash
brew install ghchinoy/tap/credentialctl
```

Or fetch the prebuilt `libcredentio_c` shared library (`linux-amd64`, `darwin-arm64`, zero pip deps required):

```bash
./skills/c2pa-inspect/scripts/fetch_native_lib.sh
```

### 1. Inspect a Single Asset

```bash
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py sample.jpg
# Fail loudly if neither credentialctl nor libcredentio_c is available:
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py --require-native sample.jpg
```

### 2. Inspect a Directory with Recursive Scanning

```bash
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py --dir ./media --recursive
```

### 3. Generate Machine-Readable JSON for Agent Tooling

```bash
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py asset1.jpg asset2.png --json
```

### 4. Filter by Provenance Status

```bash
# Filter only assets with generative AI attribution or training opt-outs
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py --dir ./assets --filter ai-only

# Filter only unsigned assets requiring credentials
python3 skills/c2pa-inspect/scripts/inspect_c2pa.py --dir ./assets --filter unsigned
```

### 5. Sign Assets Locally (via `credentialctl`)

```bash
credentialctl sign artwork.png -o artwork_signed.png --source-type ai --ai-opt-out --json
```

---

## Supported Media Formats

| Format | Extensions | Detection Method |
|---|---|---|
| JPEG | `.jpg`, `.jpeg` | APP11 marker (`0xFFEB`) JUMBF superbox |
| PNG | `.png` | `caBX` / `caPt` / `caPI` chunk |
| GIF | `.gif` | Application extension / JUMBF superbox |
| TIFF / DNG | `.tif`, `.tiff`, `.dng` | TIFF header / DNG tag inspection |
| WebP | `.webp` | RIFF `JUMB` / `C2PA` chunk |
| AVIF / HEIC | `.avif`, `.heic` | ISOBMFF `ftyp` and `c2pa` / `uuid` box |
| MP4 / MOV | `.mp4`, `.mov` | ISOBMFF `moov` / `uuid` box |
| Audio | `.mp3`, `.wav`, `.flac`, `.m4a` | ID3v2 / MPEG sync, RIFF `C2PA`, or container boxes |
| PDF | `.pdf` | Embedded file stream / JUMBF manifest store |
| OOXML Office | `.docx`, `.pptx`, `.xlsx` | ZIP Central Directory (`word/`, `ppt/`, `xl/`) + C2PA entry |
| Manifest | `.c2pa` | Standalone C2PA manifest store |

---

## License

This project is licensed under the Apache 2.0 License.
