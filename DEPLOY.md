# Deploying the Credit Risk app on AWS (free plan)

One small EC2 server runs the Streamlit app in Docker on port 80.

| Piece | Where |
|---|---|
| Streamlit app + XGBoost model | Docker container `credit-risk` (image built from `Dockerfile`) |
| Server | EC2 `t3.micro` (2 vCPU, 1 GB + 2 GB swap), Amazon Linux 2023, 16 GB disk |
| Address | Elastic IP (stays the same after stop/start) |

## Steps

1. **AWS CloudShell** (region selector top right, e.g. Europe (Stockholm)):

   ```bash
   curl -fsSL https://raw.githubusercontent.com/mohamedsahadm786/credit-risk-analysis/aws-redeploy/deploy/aws_setup.sh -o aws_setup.sh && bash aws_setup.sh
   ```

   It creates the security group (port 80), the Elastic IP and the instance
   (`credit-risk-server`). On first boot the server installs Docker, clones this
   branch, checks the model loads and predicts, and starts the app. The script
   waits until the site answers (usually 5-10 minutes) and prints its address.
   There are no keys or passwords to enter.

   Accounts on AWS's "projects" sign-up are locked to one region; the default
   is `eu-north-1`. Use `REGION=... bash aws_setup.sh` otherwise.

2. Open `http://<elastic-ip>/`.

## Day-to-day

Connect: **EC2 → Instances → credit-risk-server → Connect → EC2 Instance Connect → Connect**.

| Task | Command (on the server) |
|---|---|
| Logs | `sudo docker logs -f credit-risk` |
| Pull new code + redeploy | `sudo bash /opt/credit-risk/deploy/server_deploy.sh --update` |
| First-boot log | `sudo tail -40 /var/log/credit-risk-bootstrap.log` |

Stop the instance from the EC2 console when you're not demoing; Start brings
the app back on the same address after ~2 minutes (the container restarts by itself).

**Delete everything:**

```bash
curl -fsSL https://raw.githubusercontent.com/mohamedsahadm786/credit-risk-analysis/aws-redeploy/deploy/aws_teardown.sh -o aws_teardown.sh && bash aws_teardown.sh
```

## Dependency versions

The saved model (`models/best_model.pkl`) is an XGBoost 3.1.0 classifier and the
encoders were made with scikit-learn 1.7.0, so `requirements.txt` pins that model
stack (plus NumPy/pandas/SciPy of the same period). Streamlit is a current release.
`requirements.lock.txt` pins every package for the Docker image.

Run locally:

```bash
pip install -r requirements.txt
streamlit run app/app.py
```
