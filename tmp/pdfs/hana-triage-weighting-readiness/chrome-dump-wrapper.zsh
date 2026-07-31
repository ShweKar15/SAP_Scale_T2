#!/bin/zsh
set -u

chrome_bin="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
work_dir="$(mktemp -d /private/tmp/codex-chrome-dump.XXXXXX)"
stdout_file="${work_dir}/stdout.html"
stderr_file="${work_dir}/stderr.log"
browser_pid=""
adjusted_args=()

for argument in "$@"; do
  if [[ "${argument}" == "--headless" ]]; then
    adjusted_args+=("--headless=new")
  elif [[ "${argument}" == --window-size=* ]]; then
    dimensions="${argument#--window-size=}"
    viewport_width="${dimensions%%,*}"
    viewport_height="${dimensions##*,}"
    adjusted_args+=("--window-size=${viewport_width},$((viewport_height + 143))")
  else
    adjusted_args+=("${argument}")
  fi
done

cleanup() {
  if [[ -n "${browser_pid}" ]] && kill -0 "${browser_pid}" 2>/dev/null; then
    kill -KILL "${browser_pid}" 2>/dev/null || true
    wait "${browser_pid}" 2>/dev/null || true
  fi
  rm -f "${stdout_file}" "${stderr_file}"
  rmdir "${work_dir}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

"${chrome_bin}" \
  --disable-breakpad \
  --disable-crash-reporter \
  "${adjusted_args[@]}" \
  >"${stdout_file}" \
  2>"${stderr_file}" &
browser_pid=$!

deadline=$((SECONDS + 45))
while (( SECONDS < deadline )); do
  if grep -Eq 'data-portable-chart-extraction=|id="data-analytics-portable-verifier-result"' "${stdout_file}" 2>/dev/null; then
    sleep 0.2
    kill -TERM "${browser_pid}" 2>/dev/null || true
    sleep 0.2
    kill -KILL "${browser_pid}" 2>/dev/null || true
    wait "${browser_pid}" 2>/dev/null || true
    cat "${stdout_file}"
    exit 0
  fi
  if ! kill -0 "${browser_pid}" 2>/dev/null; then
    wait "${browser_pid}"
    status=$?
    cat "${stdout_file}"
    if (( status != 0 )); then
      cat "${stderr_file}" >&2
    fi
    exit "${status}"
  fi
  sleep 0.1
done

cat "${stderr_file}" >&2
exit 124
