#!/usr/bin/env bash
# Run on a trusted workstation. Pair each stable T3 identity once, never
# the headless Service itself (its DNS answer contains all ready workers).
set -euo pipefail

case "${T3_WORKER:-all}" in
  all) workers=(0 1 2) ;;
  0|1|2) workers=("$T3_WORKER") ;;
  *) echo "Choose worker=0, 1, 2 or all" >&2; exit 1 ;;
esac

primary_environment() {
  kubectl -n agents exec -i deploy/t3code -c t3code -- t3 environment "$@"
}

links=$(primary_environment list --json </dev/null)
urls=()
for ordinal in "${workers[@]}"; do
  pod="t3code-worker-$ordinal"
  url="https://$pod.t3code-worker.agents.svc.cluster.local:8443"
  urls+=("$url")
  # Never replace stale identities or change permissions on a rerun.
  count=$(jq -er --arg url "$url" '[.[] | select(.urls | index($url))] | length' <<<"$links")
  if [[ "$count" == 0 ]]; then
    # The code travels over stdin. Keep it out of logs, Git and process arguments.
    kubectl -n agents exec "pod/$pod" -c t3code -- \
      t3 auth pairing create --label primary --base-url "$url" --ttl 2m --json |
      jq -er --arg url "$url" 'select(.credential | test("^[^[:space:]]+$")) | $url + " " + .credential' |
      primary_environment link --from - --access approval-required
  fi
done

primary_environment list --json </dev/null |
  jq -er --args '
    . as $links | [$ARGS.positional[] as $url |
      [$links[] | select(.urls | index($url))] as $matches |
      if ($matches | length) == 1 and $matches[0].status == "reachable"
          and $matches[0].access == "approval-required"
      then $matches[0].environmentId
      else error("Check \($url) identity, reachability and access in t3 environment list.")
      end
    ] | if (unique | length) == length then "\(length) distinct worker(s) reachable (approval-required)"
        else error("Multiple worker addresses share an environment ID.") end
  ' "${urls[@]}"
