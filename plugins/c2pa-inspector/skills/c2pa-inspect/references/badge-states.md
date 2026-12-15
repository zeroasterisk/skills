# Badge States and Validation Criteria

This reference outlines the four C2PA inspector badge states, validation status codes, exit code semantics, and cryptographic trust evaluation.

---

## 1. Badge States Overview

A media asset evaluated for C2PA provenance resolves to one of four badge states:

```text
               +-------------------------------------+
               |           File Submitted            |
               +-------------------------------------+
                                  |
                         [ Has C2PA Manifest? ]
                         /                    \
                       No                      Yes
                      /                          \
            +-----------------+         [ Native Engine Used? ]
            |    UNSIGNED     |         /                     \
            | (Exit Code: 1)  |       No                       Yes
            +-----------------+      /                           \
                           +-----------------+         [ Signature & Hash Valid? ]
                           |   UNVERIFIED    |         /                         \
                           | (Exit Code: 1)  |       No                           Yes
                           +-----------------+      /                               \
                                          +-----------------+              +-----------------+
                                          |     INVALID     |              |     SIGNED      |
                                          | (Exit Code: 2)  |              | (Exit Code: 0)  |
                                          +-----------------+              +-----------------+
```

### 1. `SIGNED` (Cryptographically Verified Content Credentials)
- **Description:** The media asset contains a valid, well-formed C2PA manifest store verified by `credentialctl` or native `libcredentio_c`.
- **Criteria:** The claim signature verifies against the signing certificate, the media byte hash matches the manifest assertion, and no fatal validation errors exist.
- **Exit Code:** `0`

### 2. `UNVERIFIED` (Heuristic Container Match Only, Not Cryptographically Verified)
- **Description:** The pure-Python heuristic fallback detected C2PA container structures (e.g. JPEG APP11 JUMBF, PNG `caBX`/`caPt`/`caPI`, RIFF `JUMB`/`C2PA`, ISOBMFF C2PA UUID, or OOXML C2PA ZIP entries), **without** verifying signatures, certificate chains, or byte hashes.
- **Criteria:** Neither `credentialctl` nor `libcredentio_c` was available (or `--engine fallback` was explicitly requested). The pure-Python fallback **never** reports `SIGNED`.
- **Exit Code:** `1` (on single-asset scans or under `--filter signed`; `0` on broad multi-file informational scans). Pass `--require-native` to fail with exit code `3` instead of falling back.

### 3. `UNSIGNED` (No Content Credentials)
- **Description:** The media asset contains no C2PA manifest store or JUMBF metadata.
- **Criteria:** The file was parsed successfully, but no provenance headers or Content Credentials boxes were detected.
- **Exit Code:** `1` (on single-asset scans or under `--filter signed`; `0` on broad multi-file informational scans)

### 4. `INVALID` (Validation Failure, Tampering, or Engine Error)
- **Description:** The media asset contains C2PA metadata that failed validation, or the native engine reported a processing, I/O, or format error.
- **Criteria:** Triggered by any fatal error, such as a hash mismatch (file altered after signing), invalid signature, expired/revoked/untrusted certificate (when trust checks are enforced), corrupted JUMBF block, or non-`CR_STATUS_NO_CREDENTIALS` native status codes (`CR_STATUS_INVALID_ARGUMENT`, `CR_STATUS_IO_ERROR`, `CR_STATUS_INTERNAL_ERROR`, `CR_STATUS_UNSUPPORTED_FORMAT`).
- **Exit Code:** `2`

---

## 2. Common Validation Status Codes

| Status Code | Severity | Explanation |
|---|---|---|
| `claimSignature.validated` | Info / Success | The digital signature over the claim is cryptographically valid. |
| `signingCredential.trusted` | Info / Success | The signing certificate chains to a trusted root in the trust store. |
| `assertion.hashedURI.match` | Info / Success | Assertion byte hashes match manifest declarations. |
| `claimSignature.unverified` | Warning | Pure-Python fallback detected C2PA container markers without cryptographic verification. |
| `hash.data.mismatch` | Error | The media file content was modified after the manifest was signed. |
| `claimSignature.invalid` | Error | The signature cannot be verified with the embedded public key. |
| `signingCredential.untrusted` | Warning / Error | Certificate valid, but root CA is not present in local trust anchors. |
| `timestamp.mismatch` | Warning / Error | The RFC 3161 timestamp could not be verified against the TSA anchor. |

---

## 3. Trust Anchor Verification

Google Credentio supports two independent trust anchor sets:

1. **Claim Signer Trust Anchors (`--claim-signer-trust`):** PEM-encoded root and intermediate certificates used to verify the signer who authored the claim.
2. **Time-Stamp Authority (TSA) Trust Anchors (`--tsa-trust`):** PEM-encoded certificates used to verify RFC 3161 timestamps attached to the signature.

When evaluating files in testing or development environments without local root certificates, `--skip-trust-checks` (the default when no trust PEMs are supplied) verifies signature mathematics and hash integrity without failing on unknown certificate authorities.

> **Engine note:** `credentialctl v0.3.1+` supports `--claim-signer-trust` and `--tsa-trust` directly. When an older `credentialctl` (`v0.3.0` or earlier) is installed and custom trust PEM flags are passed to `inspect_c2pa.py` in `--engine auto` mode, the dispatcher routes automatically to native `libcredentio_c` (via stdlib `ctypes`).
