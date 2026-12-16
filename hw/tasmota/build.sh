#!/usr/bin/env bash
# Build the Tasmota image for the temperature node.
#
# Clones the pinned Tasmota release outside this repository, applies the driver
# patches from patches/, drops the override files in, builds the tasmota32s3
# environment and copies the factory image into hw/tasmota/dist/ next to this
# script.
set -euo pipefail
umask 077

# Latest stable release at build-kit creation time. Keep both in step: the SHA
# is the commit the tag peels to and is what the checkout is verified against.
TASMOTA_TAG="v16.0.0"
TASMOTA_SHA="1c2173927cdf1be61759bcc3b064b9511a18e5d7"
TASMOTA_URL="https://github.com/arendst/Tasmota"

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$KIT_DIR/../.." && pwd)"
TASMOTA_SRC="${TASMOTA_SRC:-$HOME/.cache/firealarm-tasmota}"
# Private PlatformIO core, kept out of the checkout so that an edited or stale
# tool package never looks like part of the pinned tree.
PIO_CORE="${TASMOTA_PIO_CORE:-$HOME/.cache/firealarm-tasmota-pio-core}"
DIST_DIR="$KIT_DIR/dist"
FIRMWARE_NAME="tasmota32s3.factory.bin"
PATCHES=("$KIT_DIR/patches/aht2x-fresh-sample.patch" "$KIT_DIR/patches/firealarm-node.patch" "$KIT_DIR/patches/mqtt-tls.patch" "$KIT_DIR/patches/ap-setup.patch")

die() { echo "error: $*" >&2; exit 1; }

# Absolute, symlink-free path; the destination does not have to exist yet.
canonical_path() {
  python3 -c 'import os, sys; print(os.path.realpath(os.path.abspath(os.path.expanduser(sys.argv[1]))))' "$1"
}

# Smoke ADC pin. Defaults to GPIO1 (header A0 in the pin map); override with
# FIRE_ADC_GPIO. Leave this GPIO unassigned in Tasmota.
if [[ -z "${FIRE_ADC_GPIO:-}" ]]; then
  FIRE_ADC_GPIO=1
  echo "FIRE_ADC_GPIO not set; using default GPIO1" >&2
fi
case "$FIRE_ADC_GPIO" in
  [1-9]|10) ;;
  *) die "set FIRE_ADC_GPIO to a verified free ESP32-S3 ADC1 GPIO (1-10)" ;;
esac

REPO_ROOT="$(canonical_path "$REPO_ROOT")"
TASMOTA_SRC="$(canonical_path "$TASMOTA_SRC")"
PIO_CORE="$(canonical_path "$PIO_CORE")"

for path in "$TASMOTA_SRC" "$PIO_CORE"; do
  case "$path" in
    "$REPO_ROOT" | "$REPO_ROOT"/*)
      die "$path is inside the repository; point TASMOTA_SRC and TASMOTA_PIO_CORE elsewhere" ;;
  esac
done
[ "$PIO_CORE" != "$TASMOTA_SRC" ] || die "TASMOTA_PIO_CORE must not be TASMOTA_SRC"

export FIRE_PAIR_HEADER="$KIT_DIR/fire-pair.h"
export FIRE_SETUP_HEADER="$KIT_DIR/fire-setup.h"
PIO_BIN="$(command -v pio || true)"
[ -n "$PIO_BIN" ] || PIO_BIN="$HOME/.platformio/penv/bin/pio"
[ -x "$PIO_BIN" ] || die "PlatformIO not found on PATH or at ~/.platformio/penv/bin/pio"
# A venv whose base Python was uninstalled still has an executable pio script,
# so run it to catch a dead interpreter before the build starts.
"$PIO_BIN" --version >/dev/null 2>&1 ||
  die "$PIO_BIN does not run; recreate PlatformIO's venv: python3 -m venv --clear ~/.platformio/penv && ~/.platformio/penv/bin/pip install platformio"

verify_checkout() {
  local head
  head="$(git -C "$TASMOTA_SRC" rev-parse HEAD 2>/dev/null)" ||
    die "$TASMOTA_SRC is not a git checkout; delete it with: rm -rf $TASMOTA_SRC"
  [ "$head" = "$TASMOTA_SHA" ] ||
    die "$TASMOTA_SRC is at $head but $TASMOTA_TAG is $TASMOTA_SHA; refusing to build. Delete the cache with: rm -rf $TASMOTA_SRC"
}

mkdir -p "$(dirname "$TASMOTA_SRC")" "$(dirname "$PIO_CORE")"

if [ -e "$TASMOTA_SRC" ]; then
  verify_checkout
  echo "reusing $TASMOTA_SRC at $TASMOTA_SHA ($TASMOTA_TAG)"
else
  git clone --depth 1 --branch "$TASMOTA_TAG" "$TASMOTA_URL" "$TASMOTA_SRC"
  verify_checkout
fi

# Reset patch-owned paths to the pin even if the cache has older patch content.
for patch in "${PATCHES[@]}"; do
  paths="$(git -C "$TASMOTA_SRC" apply --numstat "$patch")"
  while IFS=$'\t' read -r added removed file; do
    if git -C "$TASMOTA_SRC" cat-file -e "$TASMOTA_SHA:$file" 2>/dev/null; then
      git -C "$TASMOTA_SRC" restore --source="$TASMOTA_SHA" --worktree -- "$file"
    else
      rm -f -- "$TASMOTA_SRC/$file"
    fi
  done <<<"$paths"
done

# One-time move of the core directory older runs kept inside the checkout.
if [ -d "$TASMOTA_SRC/.pio-core" ] && [ ! -e "$PIO_CORE" ]; then
  mv "$TASMOTA_SRC/.pio-core" "$PIO_CORE"
  echo "moved the old PlatformIO core to $PIO_CORE"
fi

mkdir -p "$PIO_CORE"

# The SHA only covers committed content: an edited driver or extra script in the
# cached worktree would be built and hashed without changing HEAD.
DIRTY="$(git -C "$TASMOTA_SRC" status --porcelain)" ||
  die "cannot read the state of $TASMOTA_SRC; delete it with: rm -rf $TASMOTA_SRC"
[ -z "$DIRTY" ] || {
  echo "$DIRTY" >&2
  die "$TASMOTA_SRC has local changes; refusing to build a firmware that is not the pinned $TASMOTA_TAG tree. Delete the cache with: rm -rf $TASMOTA_SRC  (full reset, toolchain included: rm -rf $TASMOTA_SRC $PIO_CORE)"
}

# Git-ignored files are invisible to the check above but still steer the build:
# platformio.ini loads platformio_tasmota_cenv.ini and any other root *.ini,
# and ignored headers or drivers under tasmota/ are compiled in. Allowed are
# the two override files this script copies, the cenv file while it is still
# the pinned sample the build itself copies there, and the header the build
# generates.
FOREIGN_INPUTS=""
# git status --porcelain quotes unusual paths and collapses a fully ignored
# directory into one line, so list the ignored files themselves. The .pio
# build cache is excluded; a failed listing stops the build.
IGNORED_INPUTS="$(git -C "$TASMOTA_SRC" ls-files --others --ignored --exclude-standard -z -- \
  '*.ini' 'tasmota/' ':(exclude).pio/**' | tr '\0' '\n')" ||
  die "cannot list the git-ignored files in $TASMOTA_SRC"
while IFS= read -r file; do
  case "$file" in
    tasmota/*.h | tasmota/*.ino | tasmota/*.hpp | tasmota/*.c | tasmota/*.cpp | tasmota/user/*) ;;
    *.ini) [ "${file#*/}" = "$file" ] || continue ;;  # root only
    *) continue ;;
  esac
  case "$file" in
    platformio_override.ini | tasmota/user_config_override.h | tasmota/tasmota_defines_for_berry.h) ;;
    platformio_tasmota_cenv.ini)
      cmp -s "$TASMOTA_SRC/$file" "$TASMOTA_SRC/platformio_tasmota_cenv_sample.ini" ||
        FOREIGN_INPUTS+="$file (differs from platformio_tasmota_cenv_sample.ini)"$'\n'
      ;;
    *) FOREIGN_INPUTS+="$file"$'\n' ;;
  esac
done <<<"$IGNORED_INPUTS"
[ -z "$FOREIGN_INPUTS" ] || {
  printf '%s' "$FOREIGN_INPUTS" >&2
  die "$TASMOTA_SRC holds git-ignored files that change the build and that this script does not write. Remove them and build again. The two override files and a platformio_tasmota_cenv.ini identical to the pinned sample are allowed."
}

for patch in "${PATCHES[@]}"; do
  git -C "$TASMOTA_SRC" apply "$patch" || die "could not apply $patch to $TASMOTA_TAG"
done

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$@" | cut -d' ' -f1
  else
    shasum -a 256 "$@" | cut -d' ' -f1
  fi
}

# SCons misses the headers behind the driver's macro includes.
header_hashes="$(sha256_of "$FIRE_PAIR_HEADER" "$FIRE_SETUP_HEADER" \
  "$REPO_ROOT/hw/firmware/lib/provision/provision.h" \
  "$REPO_ROOT/hw/firmware/src/setup_page.h" "$REPO_ROOT/hw/firmware/src/setup_wifi.h")"
{
  printf '#define FIRE_ADC_GPIO %s\n' "$FIRE_ADC_GPIO"
  printf '// Firealarm header SHA-256: %s\n' "${header_hashes//$'\n'/ }"
  cat "$KIT_DIR/user_config_override.h"
} > "$TASMOTA_SRC/tasmota/user_config_override.h"
cp "$KIT_DIR/platformio_override.ini" "$TASMOTA_SRC/platformio_override.ini"

# Private core dir: Tasmota's platform pins its own Arduino framework version,
# and the shared ~/.platformio/packages holds other projects' versions of the
# same package, which makes package resolution fail mid-build.
run_build() {
  (cd "$TASMOTA_SRC" && PLATFORMIO_CORE_DIR="$PIO_CORE" "$PIO_BIN" run -e tasmota32s3)
}

SAFEBOOT="$TASMOTA_SRC/variants/tasmota/tasmota32s3-safeboot.bin"
CORE_PY="$PIO_CORE/penv/bin/python"
retried_safeboot=false
retried_colorama=false
for attempt in 1 2 3; do
  missing_safeboot=false
  [ -e "$SAFEBOOT" ] || missing_safeboot=true
  if run_build; then
    build_status=0
    break
  else
    build_status=$?
  fi
  [ "$attempt" -lt 3 ] || break

  # The attempt that downloads safeboot can crash when it starts the size tool.
  # The next attempt finds the downloaded file.
  if ! "$retried_safeboot" && "$missing_safeboot" && [ -s "$SAFEBOOT" ]; then
    retried_safeboot=true
    echo "retrying the Tasmota build with the newly downloaded safeboot image" >&2
  elif ! "$retried_colorama" && [ -x "$CORE_PY" ] && ! "$CORE_PY" -c 'import colorama' 2>/dev/null; then
    # Tasmota imports colorama, which the ESP32 platform's private Python can lack.
    # This pinned version comes from pip's configured index without a hash.
    retried_colorama=true
    echo "retrying the Tasmota build after installing colorama in the private core" >&2
    "$CORE_PY" -m ensurepip >/dev/null 2>&1 || true
    "$CORE_PY" -m pip install --quiet "colorama==0.4.6" || die "could not install colorama into $PIO_CORE/penv"
  else
    break
  fi
done
if [ "$build_status" -ne 0 ]; then
  echo "error: build failed; the log above shows the first failing step" >&2
  exit "$build_status"
fi

BUILT="$TASMOTA_SRC/build_output/firmware/$FIRMWARE_NAME"
[ -f "$BUILT" ] || die "build finished but $BUILT is missing"

mkdir -p "$DIST_DIR"
cp "$BUILT" "$DIST_DIR/$FIRMWARE_NAME"

echo "firmware: $DIST_DIR/$FIRMWARE_NAME"
echo "sha256:   $(sha256_of "$DIST_DIR/$FIRMWARE_NAME")"
echo "pair header sha256: $(sha256_of "$FIRE_PAIR_HEADER")"
for patch in "${PATCHES[@]}"; do
  echo "patch:    $patch"
  echo "sha256:   $(sha256_of "$patch")"
done
