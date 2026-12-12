#!/usr/bin/env bash
# Deployed consumer: original TA/MT13 plus isolated Huatai consultation; no schedule changes.
# morning/evening FIRST SECOND COMPANY OUT ; weekly ASOF OUT
# evening-view CONSUMER_DIR NOTES_JSON OUT
set -uo pipefail
HERE="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$HERE"
export PYTHONPATH="$HERE"
export MT1_TRACKING_SCOPE="${MT1_TRACKING_SCOPE:-$HOME/work/investment/reference/tracking-scope.json}"
PHASE="${1:?phase required}"; shift
if [ "$PHASE" = evening-view ]; then
  exec python3 -m mt1.huatai_view publish --consumer "$1" --input "$2" --out "$3"
fi
ROOT="${MT13_LEDGER_ROOT:?choose an independently reviewed isolated root}"
# Existing investment agent writes a reviewed batch then reruns this same entry.
# Failure is explicit and isolated; never pretend a failed review was applied.
if [ -n "${TA10_REVIEW_FILE:-}" ]; then
  timeout 30 python3 -m mt1.ta_workflow apply --batch "$TA10_REVIEW_FILE" \
    || printf '%s\n' '{"status":"research_review_writeback_failed","owner":"investment-agent","not_published":true}'
fi
case "$PHASE" in
  morning|evening)
    if [ "$PHASE" = evening ]; then
      # Same original report directory is the idempotency boundary, including TA reruns.
      HUATAI_BASE="$(dirname "$(readlink -f "$1")")/huatai-evening"
      python3 -m mt1.huatai_daily start --base "$HUATAI_BASE" --phase "$PHASE" \
        || printf '%s\n' '{"status":"huatai_batch_failed_original_report_continues"}'
      export HUATAI_REPORT_BASE="$HUATAI_BASE"
    fi
    timeout 30 python3 -m mt1.action_loop report-cycle --phase "$PHASE" \
      --root "$ROOT" --section-one "$1" --section-two "$2" \
      --company-section "$3" --out "$4" \
      || printf '%s\n' '{"status":"technical_consumer_failed_keep_original_report","not_published":true}'
    ;;
  weekly)
    timeout 30 python3 -m mt1.action_loop report-cycle --phase weekly \
      --root "$ROOT" --asof "$1" --out "$2" \
      || printf '%s\n' '{"status":"technical_weekly_failed_keep_other_sections","not_published":true}'
    ;;
  *) printf '%s\n' 'unsupported phase' >&2; exit 2;;
esac
