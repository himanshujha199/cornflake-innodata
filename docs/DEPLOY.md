# Live web UI: how to deploy it

The web UI (`webui/app.py`) lets judges test the factory in a browser with no local setup:

- **Overview:** the 13 checks for all 8 tasks.
- **Browse tasks:** the requirement, reference solution, hidden tests and Dockerfile of every task.
- **Run a live check:** runs the real `factory` command in Docker and streams the output:
  - Harbor with no changes (reward 0.0) or with the reference solution (reward 1.0)
  - grading the untouched code or the reference solution
  - the cheat attempt, which must score 0.0
- **Evidence report:** `evidence/REPORT.md`.

Safety:

- Replay mode is forced, so no model is called and no API key is needed or used.
- Visitors can only pick a task and one of six fixed actions.
- Only one run happens at a time, with a 20 minute limit.
- Task containers have no network.

## Option 0: a free cloud VM that stays on (recommended, no laptop needed)

Oracle Cloud's Always Free tier includes an Arm VM with up to 4 cores and 24 GB of memory, free with no time limit. That is enough to run Docker, Harbor and the web UI all the time.

1. Sign up at cloud.oracle.com with a personal email. A card is needed to verify your identity, but Always Free resources are never charged. Pick a home region close to you. You cannot change it later.
2. Go to **Compute**, then **Instances**, then **Create instance**:
   - Image: **Canonical Ubuntu 24.04**.
   - Shape: **Ampere VM.Standard.A1.Flex** with 2 to 4 OCPUs and 12 to 24 GB memory. The card shows "Always Free eligible".
   - Boot volume: 100 GB, which is within the free 200 GB.
   - Keep "Assign a public IPv4 address" on, and download the SSH private key it offers.
3. When the instance is running, copy its public IP and connect:
   `ssh -i <downloaded-key> ubuntu@<public-ip>`
4. On the VM, run the setup script. It takes 20 to 30 minutes and prints the public link at the end.
   ```bash
   curl -fsSL https://raw.githubusercontent.com/himanshujha199/cornflake-innodata/main/webui/server_setup.sh | bash
   ```
5. Open the link in a private window and click every button once.

The web UI and the tunnel run as services, so they keep running when you close SSH and come back after a reboot. No ports need to be opened, because the tunnel connects out to Cloudflare.

The quick-tunnel link only changes if the VM restarts. To show the current link:
`sudo journalctl -u taskfactory-tunnel | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1`

**If Oracle says "Out of capacity"** for the A1 shape:
- try another availability domain, or try again a few hours later
- or use the free AMD shape **VM.Standard.E2.1.Micro**. It has only 1 GB of memory, so the script adds 4 GB of swap. It works, but the first runs are slow.

## Option A: your own Linux laptop plus a Cloudflare quick tunnel

About 20 minutes the first time. These steps are for Arch-based systems (Garuda). On other systems, use your package manager.

```bash
# 1. tools (skip what you already have)
sudo pacman -S --needed docker docker-compose docker-buildx git uv cloudflared
sudo systemctl enable --now docker
sudo usermod -aG docker $USER          # then log out and back in

# 2. code
git clone https://github.com/himanshujha199/cornflake-innodata.git
cd cornflake-innodata
uv sync
uv run factory doctor                  # must end with "All required checks passed."

# 3. warm up: builds every task image once, so judges never wait for a build (10 to 15 min)
uv run factory harbor tasks/click/* reusability-demo/marshmallow/* --agent oracle

# 4. start the web UI (terminal 1)
./webui/start.sh                       # open http://127.0.0.1:8501 and click through each tab once

# 5. make it public (terminal 2)
cloudflared tunnel --url http://localhost:8501
```

Step 5 prints a link like `https://some-words.trycloudflare.com`. Open it in a private window on your phone to check it works. Then send it to the organisers.

Keep it running for the whole judging window:

- Plug the laptop in and stop it from sleeping, for example by running this in a third terminal: `systemd-inhibit --what=idle:sleep:handle-lid-switch --why="hackathon demo" sleep infinity`
- The quick-tunnel link changes every time `cloudflared` restarts. If it restarts, send the new link.
- For a link that survives restarts, use ngrok's free static domain instead. Sign up at ngrok.com, copy your authtoken and your free domain, then run:
  - `ngrok config add-authtoken <token>`
  - `ngrok http --url=<your-domain>.ngrok-free.app 8501`

  ngrok's free plan shows visitors a one-click warning page first.
- To stop everything, press Ctrl+C in both terminals.

## Option B: GitHub Codespaces (no laptop needed, good as a backup)

The repository includes `.devcontainer/devcontainer.json`, which sets up Python, uv and Docker and starts the web UI.

1. On the repository page, click **Code**, then **Codespaces**, then **Create codespace on main**.
   The first start takes a few minutes.
2. When the UI starts, open the **Ports** tab. Right-click port 8501, then choose **Port visibility** and **Public**.
3. Copy the forwarded address (`https://...-8501.app.github.dev`).
4. In the codespace terminal, warm up the images:
   `uv run factory harbor tasks/click/* --agent oracle`

Limits:

- A codespace stops after 30 minutes without activity. You can raise this to 4 hours at most, in GitHub Settings under Codespaces, "Default idle timeout".
- The free plan includes 120 core hours a month, which is 30 hours on the 4 core machine.

So Codespaces is good for a scheduled demo, but not for a link that must stay up for days. Restarting a stopped codespace keeps the same address.

## If something goes wrong

- **The page loads but a run fails with a Docker error:** run `uv run factory doctor` on the host and check Docker is running.
- **"Another visitor's run is in progress":** wait for it to finish. Runs take 30 seconds to 3 minutes.
- **The tunnel link shows an error 502:** the web UI is not running. Start `./webui/start.sh` again.
