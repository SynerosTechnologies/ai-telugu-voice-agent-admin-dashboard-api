#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Register a GitHub Actions runner for ONE repo on the voice-agent host, next to
# the voice agent's own runner (which it does not touch).
#
#   sudo bash deploy/install-runner.sh <repo> <runner-name> <label>
#   e.g. sudo bash deploy/install-runner.sh ai-telugu-voice-agent-admin-dashboard-api dash-api aws-gpu-host
#
# The registration token (repo -> Settings -> Actions -> Runners -> New
# self-hosted runner, the value after --token) is read without echo. It is
# single use and expires in an hour.
# ---------------------------------------------------------------------------
set -euo pipefail

repo=${1:?usage: install-runner.sh <repo> <runner-name> <label>}
name=${2:?usage: install-runner.sh <repo> <runner-name> <label>}
label=${3:?usage: install-runner.sh <repo> <runner-name> <label>}
version=2.337.0
org=SynerosTechnologies
dir=/home/deploy/actions-runner-$repo
service="actions.runner.$org-$repo.$name.service"

[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
if systemctl list-unit-files "$service" 2>/dev/null | grep -q "$service"; then
  echo "runner service $service is already installed"; exit 0
fi

read -rsp 'Runner registration token (input hidden): ' token; echo
[[ -n $token ]] || { echo "no token" >&2; exit 1; }

sudo -u deploy mkdir -p "$dir"
cd "$dir"
if [[ ! -x ./config.sh ]]; then
  sudo -u deploy curl -fsSLo r.tar.gz \
    "https://github.com/actions/runner/releases/download/v$version/actions-runner-linux-x64-$version.tar.gz"
  sudo -u deploy tar xzf r.tar.gz && rm -f r.tar.gz
fi
sudo -u deploy env RUNNER_TOKEN="$token" bash -c \
  './config.sh --unattended --url "$0" --token "$RUNNER_TOKEN" --name "$1" --labels "self-hosted,$2" --replace' \
  "https://github.com/$org/$repo" "$name" "$label"
unset token
./svc.sh install deploy
./svc.sh start
systemctl is-active "$service"
