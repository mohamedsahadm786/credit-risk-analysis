#!/usr/bin/env bash
# =====================================================================
# Credit Risk app — AWS SETUP. Run this in AWS CloudShell. One command
# does everything: on first boot the server installs Docker, clones this
# repo, builds the app and starts it on port 80.
#
# Creates, in one region (default eu-north-1 / Stockholm):
#   - Security group: web port 80 public; SSH only via EC2 Instance Connect
#   - Elastic IP (fixed public address, survives stop/start)
#   - EC2 instance: t3.micro (2 vCPU, 1 GB + 2 GB swap, free-plan eligible),
#     Amazon Linux 2023, 16 GB gp3
#
# Accounts made with AWS's "projects" sign-up are locked to one home
# Region. Pass REGION=... if yours is not eu-north-1.
#
# Safe to re-run: anything that already exists is reused.
#
# Usage:
#   bash aws_setup.sh
#   REGION=eu-north-1 INSTANCE_TYPE=t3.small bash aws_setup.sh
# =====================================================================
set -euo pipefail

REGION="${REGION:-eu-north-1}"
INSTANCE_TYPE="${INSTANCE_TYPE:-t3.micro}"
DISK_GB="${DISK_GB:-16}"
REPO_URL="${REPO_URL:-https://github.com/mohamedsahadm786/credit-risk-analysis.git}"
REPO_BRANCH="${REPO_BRANCH:-aws-redeploy}"
PROJECT="credit-risk"

export AWS_DEFAULT_REGION="$REGION"
export AWS_REGION="$REGION"   # CloudShell sets AWS_REGION, which would override AWS_DEFAULT_REGION
export AWS_PAGER=""

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '    \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

command -v aws >/dev/null || die "AWS CLI not found. Run this in AWS CloudShell."

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)" \
  || die "Could not read your AWS identity. Are you signed in?"

SG_NAME="${PROJECT}-web-sg"
INSTANCE_NAME="${PROJECT}-server"
EIP_NAME="${PROJECT}-ip"
APP_DIR="/opt/credit-risk"

cat <<EOF

This will create the following in account ${ACCOUNT_ID}, region ${REGION}:
  Security group  : ${SG_NAME}  (port 80 public, SSH via EC2 Instance Connect only)
  Elastic IP      : ${EIP_NAME}
  EC2 instance    : ${INSTANCE_NAME}  (${INSTANCE_TYPE}, ${DISK_GB} GB gp3, Amazon Linux 2023)
  Repo            : ${REPO_URL} (branch ${REPO_BRANCH})

The instance uses your AWS free-plan credits while it runs
(t3.micro is roughly \$0.01/hour plus \$0.005/hour for the IP; stop it when
you're not demoing).
EOF
read -r -p "Continue? (y/N) " answer
[[ "$answer" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 0; }

# ---------------------------------------------------------------------
say "1/4  Security group"
# ---------------------------------------------------------------------
VPC_ID="$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)"
[ "$VPC_ID" != "None" ] && [ -n "$VPC_ID" ] || die "No default VPC in $REGION. Create one: VPC console -> Actions -> Create default VPC."

SG_ID="$(aws ec2 describe-security-groups \
  --filters Name=group-name,Values="$SG_NAME" Name=vpc-id,Values="$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text)"
if [ "$SG_ID" = "None" ] || [ -z "$SG_ID" ]; then
  SG_ID="$(aws ec2 create-security-group --group-name "$SG_NAME" --vpc-id "$VPC_ID" \
    --description "Credit Risk app: web on 80, SSH via EC2 Instance Connect" \
    --query GroupId --output text)"
  ok "created $SG_NAME ($SG_ID)"
else
  ok "$SG_NAME already exists ($SG_ID)"
fi

add_ingress() {
  # Ignore "already exists" errors so re-runs are clean
  aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --ip-permissions "$1" >/dev/null 2>&1 || true
}
add_ingress '[{"IpProtocol":"tcp","FromPort":80,"ToPort":80,"IpRanges":[{"CidrIp":"0.0.0.0/0","Description":"Website"}]}]'
ok "port 80 open to the internet"

EIC_PL="$(aws ec2 describe-managed-prefix-lists \
  --filters Name=prefix-list-name,Values="com.amazonaws.${REGION}.ec2-instance-connect" \
  --query 'PrefixLists[0].PrefixListId' --output text 2>/dev/null || echo None)"
if [ "$EIC_PL" != "None" ] && [ -n "$EIC_PL" ]; then
  add_ingress "[{\"IpProtocol\":\"tcp\",\"FromPort\":22,\"ToPort\":22,\"PrefixListIds\":[{\"PrefixListId\":\"${EIC_PL}\",\"Description\":\"EC2 Instance Connect\"}]}]"
  ok "SSH allowed only from EC2 Instance Connect (browser terminal)"
else
  warn "EC2 Instance Connect prefix list not found; the browser terminal may not connect"
fi

# ---------------------------------------------------------------------
say "2/4  Elastic IP (fixed public address)"
# ---------------------------------------------------------------------
EIP_ALLOC="$(aws ec2 describe-addresses --filters Name=tag:Name,Values="$EIP_NAME" \
  --query 'Addresses[0].AllocationId' --output text)"
if [ "$EIP_ALLOC" = "None" ] || [ -z "$EIP_ALLOC" ]; then
  EIP_ALLOC="$(aws ec2 allocate-address --domain vpc \
    --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=${EIP_NAME}},{Key=Project,Value=${PROJECT}}]" \
    --query AllocationId --output text)"
  ok "allocated Elastic IP"
else
  ok "Elastic IP already allocated"
fi
PUBLIC_IP="$(aws ec2 describe-addresses --allocation-ids "$EIP_ALLOC" --query 'Addresses[0].PublicIp' --output text)"
ok "site will be at: http://${PUBLIC_IP}"

# ---------------------------------------------------------------------
say "3/4  EC2 instance"
# ---------------------------------------------------------------------
INSTANCE_ID="$(aws ec2 describe-instances \
  --filters Name=tag:Name,Values="$INSTANCE_NAME" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)"

if [ "$INSTANCE_ID" != "None" ] && [ -n "$INSTANCE_ID" ]; then
  ok "instance already exists ($INSTANCE_ID) — not creating another"
  STATE="$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" --query 'Reservations[0].Instances[0].State.Name' --output text)"
  if [ "$STATE" = "stopping" ]; then
    aws ec2 wait instance-stopped --instance-ids "$INSTANCE_ID"
    STATE="stopped"
  fi
  if [ "$STATE" = "stopped" ]; then
    aws ec2 start-instances --instance-ids "$INSTANCE_ID" >/dev/null
    ok "started it (it was stopped)"
  fi
else
  AMI_ID="$(aws ssm get-parameter \
    --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
    --query Parameter.Value --output text)"
  ok "Amazon Linux 2023 AMI: $AMI_ID"

  USER_DATA_FILE="$(mktemp)"
  cat > "$USER_DATA_FILE" <<USERDATA
#!/bin/bash
# First-boot setup: swap, Docker, git, this repo, then build and start the app.
set -euxo pipefail
exec > /var/log/credit-risk-bootstrap.log 2>&1
trap 'touch /var/log/credit-risk-bootstrap.failed' ERR

# 2 GB swap: headroom for building the image on a 1 GB machine
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile swap swap defaults 0 0' >> /etc/fstab
fi
sysctl -w vm.swappiness=10
echo 'vm.swappiness=10' > /etc/sysctl.d/99-credit-risk.conf

dnf install -y docker git
systemctl enable --now docker
usermod -aG docker ec2-user

# BuildKit builder (optional: plain docker build works without it)
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL "https://github.com/docker/buildx/releases/download/v0.29.1/buildx-v0.29.1.linux-amd64" \
  -o /usr/local/lib/docker/cli-plugins/docker-buildx \
  && chmod +x /usr/local/lib/docker/cli-plugins/docker-buildx \
  || rm -f /usr/local/lib/docker/cli-plugins/docker-buildx

if [ ! -d "${APP_DIR}/.git" ]; then
  git clone --branch "${REPO_BRANCH}" "${REPO_URL}" "${APP_DIR}"
fi
git config --system --add safe.directory "${APP_DIR}"

bash "${APP_DIR}/deploy/server_deploy.sh"
touch /var/log/credit-risk-bootstrap.done
USERDATA

  if ! INSTANCE_ID="$(aws ec2 run-instances \
      --image-id "$AMI_ID" \
      --instance-type "$INSTANCE_TYPE" \
      --security-group-ids "$SG_ID" \
      --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=${DISK_GB},VolumeType=gp3,DeleteOnTermination=true}" \
      --metadata-options "HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2" \
      --user-data "file://${USER_DATA_FILE}" \
      --tag-specifications \
        "ResourceType=instance,Tags=[{Key=Name,Value=${INSTANCE_NAME}},{Key=Project,Value=${PROJECT}}]" \
        "ResourceType=volume,Tags=[{Key=Name,Value=${INSTANCE_NAME}},{Key=Project,Value=${PROJECT}}]" \
      --query 'Instances[0].InstanceId' --output text 2>/tmp/run-instances.err)"; then
    cat /tmp/run-instances.err >&2
    die "Could not launch the instance (see the error above). If it mentions the instance type, retry with: INSTANCE_TYPE=t3.small bash aws_setup.sh"
  fi
  rm -f "$USER_DATA_FILE"
  ok "launched $INSTANCE_ID"
fi

echo "    waiting for the instance to be running..."
aws ec2 wait instance-running --instance-ids "$INSTANCE_ID"
ok "instance is running"

# ---------------------------------------------------------------------
say "4/4  Attach the Elastic IP and wait for the app"
# ---------------------------------------------------------------------
aws ec2 associate-address --allocation-id "$EIP_ALLOC" --instance-id "$INSTANCE_ID" >/dev/null
ok "$PUBLIC_IP -> $INSTANCE_ID"

echo "    the server is installing Docker and building the app (usually 5-10 minutes)..."
UP=false
for i in $(seq 1 60); do   # up to 15 minutes
  if curl -fsS -m 5 -o /dev/null "http://${PUBLIC_IP}/_stcore/health" 2>/dev/null; then
    UP=true; break
  fi
  [ $((i % 4)) -eq 0 ] && echo "    still building... ($((i / 4)) min)"
  sleep 15
done

if $UP; then
  cat <<EOF

=====================================================================
 Credit Risk app is deployed:  http://${PUBLIC_IP}/
=====================================================================
 Instance : $INSTANCE_ID  ($INSTANCE_TYPE, region $REGION)
 Stop it from the EC2 console when you're not demoing; Start brings it
 back on the same address after ~2 minutes.
=====================================================================
EOF
else
  cat <<EOF

=====================================================================
 The server is up but the app isn't answering yet.
=====================================================================
 Check what first-boot setup is doing:
 1. EC2 console -> Instances -> ${INSTANCE_NAME} -> Connect
    -> "EC2 Instance Connect" tab -> Connect
 2. Run:  sudo tail -40 /var/log/credit-risk-bootstrap.log
 To retry the build there:  sudo bash ${APP_DIR}/deploy/server_deploy.sh
=====================================================================
EOF
  exit 1
fi
