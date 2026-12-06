#!/usr/bin/env bash
set -euo pipefail

MIHOMO_BIN="${MIHOMO_BIN:-${1:-mihomo}}"

# Resolve repo root
if [[ -n "${GITHUB_WORKSPACE:-}" && -d "${GITHUB_WORKSPACE}" ]]; then
  ROOT_DIR="${GITHUB_WORKSPACE}"
elif command -v git >/dev/null 2>&1 && git rev-parse --show-toplevel >/dev/null 2>&1; then
  ROOT_DIR="$(git rev-parse --show-toplevel)"
else
  ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi

TXT_DIR="${ROOT_DIR}/config/sources/mihomo"
OUT_DIR="${ROOT_DIR}/compilation/mihomo"
mkdir -p "${OUT_DIR}"

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "ERROR: missing dependency: $1" >&2
    exit 1
  }
}

require_cmd python3

# Check mihomo
if ! command -v "${MIHOMO_BIN}" >/dev/null 2>&1; then
  if [[ -x "${MIHOMO_BIN}" ]]; then
    :
  else
    echo "ERROR: mihomo binary not found/executable: ${MIHOMO_BIN}" >&2
    exit 1
  fi
fi

# Detect behavior for mrs compile
detect_behavior() {
  local yaml_out="$1"
  if grep -Eq '^\s*-\s*IP-CIDR6?\s*,' "${yaml_out}"; then
    echo "ipcidr"
  else
    echo "domain"
  fi
}

merge_one_group() {
  local name="$1"
  local txt_file="${TXT_DIR}/${name}.txt"
  local out_yaml="${OUT_DIR}/${name}.yaml"
  local out_mrs="${OUT_DIR}/${name}.mrs"

  if [[ ! -f "${txt_file}" ]]; then
    echo "ERROR: missing txt: ${txt_file}" >&2
    exit 1
  fi

  echo "==> Merging & pruning ${name}"
  local tmp_yaml="${out_yaml}.tmp"
  local tmp_mrs="${out_mrs}.tmp"
  rm -f "${tmp_yaml}" "${tmp_mrs}"

  python3 "${ROOT_DIR}/scripts/build_mihomo_merge.py" "${name}" "${txt_file}" "${tmp_yaml}"

  echo "==> Compile ${name}"
  local behavior
  behavior="$(detect_behavior "${tmp_yaml}")"
  echo "    behavior=${behavior}"
  echo "    mrs: ${out_mrs}"
  "${MIHOMO_BIN}" convert-ruleset "${behavior}" yaml "${tmp_yaml}" "${tmp_mrs}"
  [[ -s "${tmp_mrs}" ]] || { echo "ERROR: compiler produced an empty ${name}.mrs" >&2; rm -f "${tmp_yaml}" "${tmp_mrs}"; return 1; }
  mv "${tmp_yaml}" "${out_yaml}"
  mv "${tmp_mrs}" "${out_mrs}"

  echo "    outputs:"
  ls -lh "${out_yaml}" "${out_mrs}"
}

merge_one_group "Github"
merge_one_group "Community"
merge_one_group "Gemini"
merge_one_group "AI"
merge_one_group "Direct"
merge_one_group "Proxy"

echo "All done."
