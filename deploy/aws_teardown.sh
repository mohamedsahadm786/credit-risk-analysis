#!/usr/bin/env bash
# =====================================================================
# Credit Risk app — AWS TEARDOWN: deletes everything deploy/aws_setup.sh
# created (instance + disk, Elastic IP, security group). Run in AWS CloudShell.
#
#   bash aws_teardown.sh            (REGION defaults to eu-north-1)
# =====================================================================
set -euo pipefail

REGION="${REGION:-eu-north-1}"
PROJECT="credit-risk"
export AWS_DEFAULT_REGION="$REGION"
export AWS_REGION="$REGION"   # CloudShell sets AWS_REGION, which would override AWS_DEFAULT_REGION
export AWS_PAGER=""

ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
skip() { printf '    - %s\n' "$*"; }

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
SG_NAME="${PROJECT}-web-sg"
INSTANCE_NAME="${PROJECT}-server"
EIP_NAME="${PROJECT}-ip"

cat <<EOF

This PERMANENTLY deletes, in account ${ACCOUNT_ID} / ${REGION}:
  - EC2 instance ${INSTANCE_NAME} and its disk
  - Elastic IP ${EIP_NAME}
  - Security group ${SG_NAME}
(The GitHub repo is not touched.)
EOF
read -r -p "Type 'delete' to continue: " answer
[ "$answer" = "delete" ] || { echo "Cancelled."; exit 0; }

IDS="$(aws ec2 describe-instances \
  --filters Name=tag:Name,Values="$INSTANCE_NAME" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].InstanceId' --output text)"
if [ -n "$IDS" ]; then
  # shellcheck disable=SC2086
  aws ec2 terminate-instances --instance-ids $IDS >/dev/null
  echo "    terminating $IDS (takes a minute)..."
  # shellcheck disable=SC2086
  aws ec2 wait instance-terminated --instance-ids $IDS
  ok "instance terminated"
else skip "no instance"; fi

for alloc in $(aws ec2 describe-addresses --filters Name=tag:Name,Values="$EIP_NAME" \
                 --query 'Addresses[].AllocationId' --output text); do
  aws ec2 release-address --allocation-id "$alloc"
  ok "released Elastic IP $alloc"
done

SG_ID="$(aws ec2 describe-security-groups --filters Name=group-name,Values="$SG_NAME" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || echo None)"
if [ "$SG_ID" != "None" ] && [ -n "$SG_ID" ]; then
  for _ in 1 2 3 4 5 6; do
    aws ec2 delete-security-group --group-id "$SG_ID" 2>/dev/null && { ok "deleted security group"; break; }
    sleep 10
  done
else skip "no security group"; fi

echo
echo "Done. Nothing from this project is left running in ${REGION}."
