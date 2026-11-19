#!/usr/bin/env bash
# Deploy AutoSocial to the EC2 server using your local AWS login (EC2 Instance Connect: no .pem needed).
#
#   deploy/deploy.sh <old-sha> <new-sha>     deploy the files that changed between two commits
#   deploy/deploy.sh --check                 only check AWS login + server reachability
#
# Run automatically by .githooks/pre-push when pushing to main. Safety:
#   - refuses if a server file differs from <old-sha> (someone hot-patched the server): FORCE_DEPLOY=1 overrides
#   - backs up the files it replaces to ~/autosocial/deploy-backups/<time>/ on the server
#   - pip installs when requirements.txt changed, restarts, and fails if the service isn't healthy
set -euo pipefail

REGION=us-east-1
INSTANCE=${AUTOSOCIAL_INSTANCE:-i-0b882feec603d5e07}
APP=/home/ubuntu/autosocial/app
KEY="$HOME/.ssh/autosocial_eic"
DEPLOYABLE='^(autosocial/|assets/|motion/|run\.py$|requirements\.txt$)'

say() { printf '\033[1;36m[deploy]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[deploy] %s\033[0m\n' "$*" >&2; exit 1; }

aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1 \
  || die "AWS is not logged in. Run: aws login   (then push again)"

IP=$(aws ec2 describe-instances --region $REGION --instance-ids "$INSTANCE" \
      --query "Reservations[0].Instances[0].PublicIpAddress" --output text 2>/dev/null) || die "can't look up $INSTANCE"
[ -n "$IP" ] && [ "$IP" != "None" ] || die "server $INSTANCE has no public IP (stopped?)"

[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -f "$KEY" -C autosocial-deploy
aws ec2-instance-connect send-ssh-public-key --region $REGION --instance-id "$INSTANCE" --instance-os-user ubuntu \
  --ssh-public-key "$(cat "$KEY.pub")" >/dev/null || die "EC2 Instance Connect refused the key"
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o BatchMode=yes "ubuntu@$IP")
"${SSH[@]}" true || die "can't SSH to $IP"

if [ "${1:-}" = "--check" ]; then say "AWS login OK, server $IP reachable"; exit 0; fi

OLD=${1:?old sha}; NEW=${2:?new sha}
ZERO=0000000000000000000000000000000000000000
if [ "$OLD" = "$ZERO" ] || ! git cat-file -e "$OLD^{commit}" 2>/dev/null; then
  die "don't know what the server runs (no old commit); deploy by hand or push from a branch that has origin/main"
fi
mapfile -t CHANGED < <(git diff --name-only --diff-filter=ACMR "$OLD" "$NEW" | grep -E "$DEPLOYABLE" || true)
mapfile -t DELETED < <(git diff --name-only --diff-filter=D "$OLD" "$NEW" | grep -E "$DEPLOYABLE" || true)
if [ ${#CHANGED[@]} -eq 0 ] && [ ${#DELETED[@]} -eq 0 ]; then say "nothing deployable changed"; exit 0; fi
say "server $IP: ${#CHANGED[@]} changed, ${#DELETED[@]} deleted file(s)"

# drift check: every file we replace must be what <old-sha> had (or already the new version)
hash_at() { if git cat-file -e "$1:$2" 2>/dev/null; then git show "$1:$2" | tr -d '\r' | md5sum | cut -c1-32; else echo none; fi; }
if [ "${FORCE_DEPLOY:-0}" != 1 ]; then
  HAVE=$(printf '%s\n' "${CHANGED[@]}" "${DELETED[@]}" | grep -v '^$' | "${SSH[@]}" "cd $APP && while read -r f; do if [ -f \"\$f\" ]; then echo \"\$(tr -d '\r' < \"\$f\" | md5sum | cut -c1-32) \$f\"; else echo \"none \$f\"; fi; done")
  BAD=0
  while read -r h f; do
    [ -z "$f" ] && continue
    if [ "$h" != "$(hash_at "$OLD" "$f")" ] && [ "$h" != "$(hash_at "$NEW" "$f")" ]; then
      echo "  server differs from git: $f" >&2; BAD=1; fi
  done <<<"$HAVE"
  [ $BAD = 0 ] || die "server files were changed outside git. Look at them first; FORCE_DEPLOY=1 to overwrite"
fi

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
if [ ${#CHANGED[@]} -gt 0 ]; then git archive --format=tar.gz -o "$TMP/d.tgz" "$NEW" -- "${CHANGED[@]}"; else tar czf "$TMP/d.tgz" -T /dev/null; fi
scp -q -i "$KEY" -o BatchMode=yes "$TMP/d.tgz" "ubuntu@$IP:/tmp/autosocial-deploy.tgz"
printf '%s\n' "${CHANGED[@]}" > "$TMP/list"; printf '%s\n' "${DELETED[@]}" > "$TMP/del"
scp -q -i "$KEY" -o BatchMode=yes "$TMP/list" "ubuntu@$IP:/tmp/autosocial-deploy.list"
scp -q -i "$KEY" -o BatchMode=yes "$TMP/del" "ubuntu@$IP:/tmp/autosocial-deploy.del"
REQ=0; printf '%s\n' "${CHANGED[@]}" | grep -qx requirements.txt && REQ=1

NPM=0; printf '%s\n' "${CHANGED[@]}" | grep -qx motion/package.json && NPM=1
"${SSH[@]}" "REQ=$REQ NPM=$NPM SHA=$NEW DEPLOY_NOW=${DEPLOY_NOW:-0} DEPLOY_WAIT=${DEPLOY_WAIT:-1500} bash -s" <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/autosocial/app
B=~/autosocial/deploy-backups/$(date +%Y%m%d-%H%M%S); mkdir -p "$B"
cat /tmp/autosocial-deploy.list /tmp/autosocial-deploy.del | grep -v '^$' | while read -r f; do
  if [ -f "$f" ]; then mkdir -p "$B/$(dirname "$f")"; cp -p "$f" "$B/$f"; fi; done
# a restart throws away a running Editor/Director render (it restarts from scratch): wait for them to finish,
# up to DEPLOY_WAIT seconds (default 25 min). DEPLOY_NOW=1 skips the wait.
if [ "${DEPLOY_NOW:-0}" != 1 ]; then
  for i in $(seq 1 $(( ${DEPLOY_WAIT:-1500} / 20 ))); do
    BUSY=$(/home/ubuntu/autosocial/venv/bin/python -c "
from autosocial import db
print(db.col('eprojects').count_documents({'status': {'\$in': ['ingesting', 'planning', 'rendering']}})
      + db.col('dvideos').count_documents({'status': {'\$in': ['voicing', 'rendering']}}))" 2>/dev/null || echo 0)
    [ "$BUSY" = 0 ] && break
    [ "$i" = 1 ] && echo "waiting for $BUSY running Editor/Director render(s) to finish before restarting..."
    sleep 20
  done
fi
sudo systemctl stop autosocial
tar xzf /tmp/autosocial-deploy.tgz
grep -v '^$' /tmp/autosocial-deploy.del | while read -r f; do rm -f "$f"; done || true
if [ "$REQ" = 1 ]; then /home/ubuntu/autosocial/venv/bin/pip install -q -r requirements.txt; fi
# motion graphics (Remotion): install node packages when package.json changed or they're missing
if [ -f motion/package.json ] && { [ "$NPM" = 1 ] || [ ! -d motion/node_modules ]; }; then
  (cd motion && npm install --no-audit --no-fund --silent)
fi
echo "$SHA" > DEPLOYED_SHA
sudo systemctl start autosocial
for i in $(seq 1 30); do
  sleep 2
  if systemctl is-active -q autosocial && curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8420/ | grep -qE '^(200|302|303|307|401)$'; then
    echo "healthy after $((i*2))s, backup in $B"; exit 0; fi
done
sudo journalctl -u autosocial -n 30 --no-pager -o cat
echo "SERVICE NOT HEALTHY. Restore with: cp -r $B/* /home/ubuntu/autosocial/app/ && sudo systemctl restart autosocial" >&2
exit 1
REMOTE
say "deployed $(git rev-parse --short "$NEW") to $IP"

# ---- the render worker (autosocial-worker), if one is running: same files, restart its service.
# Never fails the deploy: without a worker the main server simply does all the work itself.
WID=$(aws ec2 describe-instances --region $REGION --filters Name=tag:Name,Values=autosocial-worker Name=instance-state-name,Values=running \
      --query "Reservations[0].Instances[0].InstanceId" --output text 2>/dev/null || true)
if [ -n "$WID" ] && [ "$WID" != "None" ]; then
  WIP=$(aws ec2 describe-instances --region $REGION --instance-ids "$WID" --query "Reservations[0].Instances[0].PublicIpAddress" --output text)
  if aws ec2-instance-connect send-ssh-public-key --region $REGION --instance-id "$WID" --instance-os-user ubuntu \
       --ssh-public-key "$(cat "$KEY.pub")" >/dev/null 2>&1 \
     && scp -q -i "$KEY" -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=15 \
          "$TMP/d.tgz" "$TMP/del" "ubuntu@$WIP:/tmp/" \
     && ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=15 "ubuntu@$WIP" "REQ=$REQ NPM=$NPM SHA=$NEW bash -s" <<'WREMOTE'
set -euo pipefail
cd /home/ubuntu/autosocial/app
tar xzf /tmp/d.tgz
grep -v '^$' /tmp/del | while read -r f; do rm -f "$f"; done || true
if [ "$REQ" = 1 ]; then /home/ubuntu/autosocial/venv/bin/pip install -q -r requirements.txt; fi
if [ "$NPM" = 1 ]; then (cd motion && npm ci --no-audit --no-fund --silent); fi
echo "$SHA" > DEPLOYED_SHA
sudo systemctl restart autosocial-worker
sleep 5; systemctl is-active -q autosocial-worker && echo "worker restarted"
WREMOTE
  then say "worker $WIP updated"
  else printf '\033[1;33m[deploy] worker %s not updated (the main server does all work until it is)\033[0m\n' "$WIP" >&2
  fi
fi
