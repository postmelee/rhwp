#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/native-bench/$NATIVE_VARIANT"
mkdir -p "$report"
git rev-parse HEAD > "$report/head"
git diff HEAD --no-ext-diff --binary | sha256sum > "$report/prepared-source"
rustc -vV > "$report/rustc"
lscpu > "$report/cpu"
echo "${ImageOS:?} ${ImageVersion:?}" > "$report/image"
cat /proc/sys/kernel/random/boot_id > "$report/boot-id"
cat /proc/self/cgroup > "$report/cgroup"
findmnt -rn -t cgroup,cgroup2 -o TARGET,FSTYPE,OPTIONS > "$report/cgroup-mounts"
lsns -t cgroup -p $$ -n -o NS > "$report/cgroup-ns"
awk '/MemTotal:/ {print $2}' /proc/meminfo > "$report/memory-total-kib"
# Record limits on the current process hierarchy only. Capture the boot, namespace
# and membership separately, including when the root has no exposed hard limit.
{
  while IFS=: read -r hierarchy controllers relative; do
    if [[ "$hierarchy" == 0 && -z "$controllers" ]]; then
      mount=$(findmnt -rn -t cgroup2 -o TARGET | head -1)
      file=memory.max
    elif [[ ",$controllers," == *,memory,* ]]; then
      mount=$(findmnt -rn -t cgroup -o TARGET,OPTIONS | awk '$2 ~ /(^|,)memory(,|$)/ {print $1; exit}')
      file=memory.limit_in_bytes
    else
      continue
    fi
    test -n "$mount"
    path="$mount${relative%/}"
    while [[ "$path" == "$mount" || "$path" == "$mount/"* ]]; do
      if [[ -r "$path/$file" ]]; then
        echo "$path/$file $(cat "$path/$file")"
      fi
      [[ "$path" != "$mount" ]] || break
      path=$(dirname "$path")
    done
  done < "$report/cgroup"
} > "$report/cgroup-limits"
sha256sum Cargo.lock > "$report/lock"
export CARGO_HOME="$RUNNER_TEMP/native-bench-cargo"
export XDG_CACHE_HOME="$RUNNER_TEMP/native-bench-xdg"
export CARGO_TARGET_DIR="$RUNNER_TEMP/native-bench-target"
# Each variant begins at the same paths, with no cargo registry, git, config or build target.
for d in "$CARGO_HOME" "$XDG_CACHE_HOME" "$CARGO_TARGET_DIR"; do
  test ! -e "$d"
  mkdir "$d"
  test -z "$(ls -A "$d")"
done
df -B1 --output=avail / > "$report/disk-before"
test "${CACHE_HIT:-false}" != true
sync
echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
start=$(date +%s%N)
# Sample machine-wide available memory to detect concurrent compiler/linker pressure.
while :; do awk '/^MemAvailable:/ {print $2}' /proc/meminfo; sleep 1; done > "$report/available-kib" &
sampler=$!
trap 'kill "$sampler" 2>/dev/null || true' EXIT
/usr/bin/time -f 'elapsed_s=%e user_s=%U system_s=%S max_process_rss_kib=%M' -o "$report/resource.txt" \
  bash --noprofile --norc -eo pipefail <<'NATIVE' 2>&1 | tee "$report/native.log"
if [[ "$NATIVE_VARIANT" == prebuild ]]; then
  cargo test --locked --profile release-test --features native-skia --no-run --lib --test cli_exit_codes_native --test issue_1144_native --test regression_suite_019 --test regression_suite_003 --test regression_suite_012 --test regression_suite_005 --test regression_suite_001 --test regression_suite_010 --test regression_suite_022 --test regression_suite_006 --test regression_suite_016 --test regression_suite_027 --test regression_suite_013 --test regression_suite_011 --test regression_suite_004 --test regression_suite_020 --test regression_suite_015
fi
set -euo pipefail
case "${TEST_PROFILE}" in
  release-test)
    echo "profile=release-test event=${GITHUB_EVENT_NAME} ref=${GITHUB_REF}"
    cargo test --profile release-test --features native-skia skia --lib --verbose
    node scripts/run-rust-test.mjs --cargo-test cli_exit_codes_native -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_1144_native -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2225_missing_picture_placeholder -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test render_p37_direct_pdf_export -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7950_pdf_paint -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2083_hide_fill_page_background -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2292_chart_png_clip -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2293_chart_png_text -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7820_sixel_contract -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8150_kitty_contract -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_4961_font_decision_trace -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7902_original_frame_and_content -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8160_hwp2022_paragraph_relations -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test native_fractional_glyph_origin -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_native_glyph_replay -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_opaque_mixed_axis_image_sampling -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_print_glyph_geometry -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_symbol_fallback -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_536_native_region_cache -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_region_plan -- --profile release-test --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_host_surface -- --profile release-test --features native-skia --verbose
    ;;
  release)
    echo "profile=release event=${GITHUB_EVENT_NAME} ref=${GITHUB_REF}"
    cargo test --release --features native-skia skia --lib --verbose
    node scripts/run-rust-test.mjs --cargo-test cli_exit_codes_native -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_1144_native -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2225_missing_picture_placeholder -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test render_p37_direct_pdf_export -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7950_pdf_paint -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2083_hide_fill_page_background -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2292_chart_png_clip -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_2293_chart_png_text -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7820_sixel_contract -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8150_kitty_contract -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_4961_font_decision_trace -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_7902_original_frame_and_content -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8160_hwp2022_paragraph_relations -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test native_fractional_glyph_origin -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_native_glyph_replay -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_opaque_mixed_axis_image_sampling -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_print_glyph_geometry -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_8153_symbol_fallback -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test issue_536_native_region_cache -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_region_plan -- --release --features native-skia --verbose
    node scripts/run-rust-test.mjs --cargo-test skia_host_surface -- --release --features native-skia --verbose
    ;;
  *)
    echo "::error::Unknown test profile: ${TEST_PROFILE}"
    exit 1
    ;;
esac
NATIVE
end=$(date +%s%N)
echo "$((end-start))" > "$report/native-ns"
df -B1 --output=avail / > "$report/disk-after"
python3 scripts/ci-native-bench/verify.py "$report/native.log" > "$report/results.json"

kill "$sampler"
wait "$sampler" || true
trap - EXIT
(cd "$CARGO_HOME" && find registry/cache -type f -name '*.crate' -print0 | sort -z | xargs -0 -r sha256sum) > "$report/crate-hashes"
test -s "$report/crate-hashes"
# Discard this variant's private build data before the next cold run.
rm -rf -- "$CARGO_HOME" "$XDG_CACHE_HOME" "$CARGO_TARGET_DIR"
