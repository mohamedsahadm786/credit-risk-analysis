#!/usr/bin/env bash
# =====================================================================
# Credit Risk app — SERVER DEPLOY. Runs on the EC2 instance made by
# deploy/aws_setup.sh (first boot runs it automatically).
#
#   sudo bash /opt/credit-risk/deploy/server_deploy.sh            build + (re)start
#   sudo bash /opt/credit-risk/deploy/server_deploy.sh --update   git pull first
#
# Builds the Docker image and runs it on port 80 with auto-restart, so the
# app comes back by itself after the instance is stopped and started.
# =====================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="credit-risk:latest"
CONTAINER="credit-risk"

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run with sudo: sudo bash $0 $*"
command -v docker >/dev/null || die "Docker is not installed (first-boot setup may still be running: sudo tail -f /var/log/credit-risk-bootstrap.log)"

UPDATE=false
for arg in "$@"; do
  case "$arg" in
    --update) UPDATE=true ;;
    *) die "Unknown option: $arg (use --update)" ;;
  esac
done

if $UPDATE; then
  say "Pulling the latest code"
  git config --global --add safe.directory "$APP_DIR"
  git -C "$APP_DIR" pull --ff-only
  ok "now at $(git -C "$APP_DIR" log -1 --format='%h %s')"
fi

say "Building the app image (2-4 minutes the first time)"
docker build -t "$IMAGE" "$APP_DIR"
ok "image built"

say "Checking the model loads and predicts"
docker run --rm --entrypoint python "$IMAGE" -c "
import joblib, pandas as pd
m = joblib.load('models/best_model.pkl')
e = {c: joblib.load(f'models/{c}_encoder.pkl') for c in ['Sex', 'Housing', 'Saving accounts', 'Checking account']}
t = joblib.load('models/target_encoder.pkl')
def row(amount, months, checking):
    return pd.DataFrame({'Age': [30], 'Sex': e['Sex'].transform(['male']), 'Job': [1],
        'Housing': e['Housing'].transform(['own']), 'Saving accounts': e['Saving accounts'].transform(['little']),
        'Checking account': e['Checking account'].transform([checking]),
        'Credit amount': [amount], 'Duration': [months]})
a = t.inverse_transform(m.predict(row(300, 10, 'moderate')))[0]
b = t.inverse_transform(m.predict(row(15000, 60, 'little')))[0]
print(f'    small short loan -> {a.upper()}, large 60-month loan -> {b.upper()}')
assert a != b, 'model gives the same answer for very different applicants'
" || die "The model did not load or predict correctly (see above)."
ok "model OK"

say "Starting the app on port 80"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" --restart unless-stopped \
  -p 80:8501 --memory 700m \
  "$IMAGE" >/dev/null

for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null http://127.0.0.1/_stcore/health; then break; fi
  sleep 2
done
curl -fsS -o /dev/null http://127.0.0.1/_stcore/health || {
  docker logs --tail 50 "$CONTAINER" >&2
  die "The app did not start (logs above)."
}
ok "app is up"
docker image prune -f >/dev/null 2>&1 || true

TOKEN="$(curl -fsS -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null || true)"
PUBLIC_IP="$(curl -fsS -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo '<elastic-ip>')"

cat <<EOF

=====================================================================
 Credit Risk app is deployed:  http://${PUBLIC_IP}/
=====================================================================
 Logs        : sudo docker logs -f ${CONTAINER}
 Update code : sudo bash ${APP_DIR}/deploy/server_deploy.sh --update
=====================================================================
EOF
