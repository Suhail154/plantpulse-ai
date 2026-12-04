# PlantPulse AI — How to Download, Set Up and Run the App

**Beginner-friendly guide | GitHub + VS Code + Docker Desktop | Local computer only**

This guide is written for someone who has never run a software project before. Follow the steps in order. You do not need to buy a cloud server, create an AWS/Azure account, or pay for an AI API to run the local demo.

> **What you will run:** PlantPulse AI's web screen, Python API, PostgreSQL database and supporting local services. The browser opens the frontend; Docker starts the services in the background.

## 1. Before you start

You need:
- A Windows 10/11, macOS or Linux computer.
- Internet access for the first download and to download software/container images.
- Approximately 8 GB RAM recommended (4 GB may be slow), and at least 10–15 GB free disk space.
- Permission to install applications on the computer.

Install these free tools:

1. **Git** — downloads the project from GitHub. Download: https://git-scm.com/downloads
2. **Visual Studio Code (VS Code)** — lets you view the project and its files. Download: https://code.visualstudio.com/
3. **Docker Desktop** (Windows/macOS) or Docker Engine + Docker Compose plugin (Linux) — runs the database and app services. Download: https://www.docker.com/products/docker-desktop/

During Docker Desktop installation on Windows, choose the WSL 2 backend if the installer offers it. If Windows asks to install or update WSL, follow the Docker instructions and restart the computer. Open Docker Desktop and wait until it says Docker is running.

**Important:** VS Code alone does not start the app. Docker Desktop must be running before you use the start command.

## 2. Download PlantPulse AI from GitHub

### Option A — easiest: download ZIP

1. Open the project page: https://github.com/Suhail154/plantpulse-ai
2. Click the green **Code** button.
3. Choose **Download ZIP**.
4. When the download finishes, open your Downloads folder.
5. Right-click the ZIP file and choose **Extract All** (Windows), or double-click it (macOS).
6. Move the extracted folder somewhere easy to find, such as Documents/PlantPulse.

### Option B — use Git

1. Open the Start menu (Windows) or Terminal (macOS/Linux).
2. Run:

```bash
git clone https://github.com/Suhail154/plantpulse-ai.git
cd plantpulse-ai
```

If you see a message saying 'git is not recognized' or 'command not found', install Git and reopen the terminal.

## 3. Open the project in VS Code

1. Start VS Code.
2. Select **File → Open Folder**.
3. Select the extracted or cloned **plantpulse-ai** folder (the folder containing `docker-compose.yml` and `README.md`).
4. If VS Code asks whether you trust the authors, choose **Trust** only if you downloaded the project from the official repository above.
5. In VS Code, select **Terminal → New Terminal**. A terminal panel opens at the bottom.

Check that the terminal is in the project root. It should be the folder containing `docker-compose.yml`.

You can check by running:

```bash
dir
```

on Windows PowerShell, or:

```bash
ls
```

on macOS/Linux. You should see `docker-compose.yml`, `backend`, and `frontend`.

## 4. Prepare the local settings file

The app needs a settings file named `.env`.

1. In the VS Code terminal, make sure you are in the main `plantpulse-ai` folder.
2. Copy the example settings file:

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
```

**macOS/Linux:**
```bash
cp .env.example .env
```

3. In the VS Code file list, click the new `.env` file to view it.
4. For a first local run, the example values are suitable. Keep `RAG_PROVIDER=local` and leave `OPENAI_API_KEY=` blank. You do not need an OpenAI key for the local retrieval mode.
5. Do not share your `.env` file or upload it to GitHub. It can contain passwords and secret values.

The local Compose file supplies a development-only database password. This is for your own computer only. Do not reuse these development settings for a real factory or public server.

## 5. Start the application

First, confirm Docker Desktop is open and running.

In the VS Code terminal (from the project root), run:

```bash
docker compose up --build -d
```

What this does:
- Downloads the required service images the first time.
- Builds the PlantPulse API container.
- Starts PostgreSQL, the MQTT broker, the API, the web frontend and background workers.
- Runs database migrations as part of API startup.

The first start can take several minutes. Keep the terminal open until the command completes. A successful command returns you to the terminal prompt; it does not necessarily mean every service is ready yet.

Check the services:

```bash
docker compose ps
```

Wait until the database and API show as healthy (or running where no health check is defined). If the API is still starting, wait 30–60 seconds and check again.

## 6. Open PlantPulse AI in your browser

Open these addresses:

- **PlantPulse web app:** http://localhost:5173
- **API health check:** http://localhost:8000/health
- **API readiness check:** http://localhost:8000/ready
- **API interactive documentation:** http://localhost:8000/docs

The main app is at port 5173. The API is at port 8000. These addresses work on the same computer that is running Docker.

If the browser says it cannot connect, do not reinstall everything immediately. First check Docker and the troubleshooting section below.

## 7. Create your first local account

1. On the PlantPulse page, choose the **Register** or **Sign up** option.
2. Enter an email address and a password for this local demo.
3. Complete registration and sign in.
4. Use a test email/password, not your personal or work account password.

The local database starts empty. There is no universal pre-created demo login. The first account registration creates the initial factory/admin context according to the app's registration flow.

If registration fails, open http://localhost:8000/docs and check the response, then inspect the API logs using the commands in Troubleshooting.

## 8. Try the app with sample data

PlantPulse is an industrial monitoring and maintenance demo. Start with test data only.

A simple first-use sequence:

1. Open the equipment area and create a test item, for example **Demo Motor 01**.
2. Add sensors for that equipment, such as:
   - Temperature — unit `degC`
   - Vibration — unit `mm/s`
3. Use the telemetry CSV upload feature if available in the app. The expected column names are:

```csv
event_id,sensor_code,timestamp,value,unit
demo-reading-001,MTR-001-TEMP,2026-12-04T10:15:00Z,64.2,degC
demo-reading-002,MTR-001-VIB,2026-12-04T10:15:00Z,2.4,mm/s
```

Replace the sensor codes with the exact codes you registered in the app. The timestamp must include a timezone (the example uses UTC). Each event ID should be unique.

4. Visit the equipment page to review the readings.
5. Explore alerts, work orders, preventive maintenance, analytics and the knowledge/manual area.
6. If you upload a maintenance document, use a sample or approved test manual. In the local workflow, uploaded documents may need review/approval before normal question answering can retrieve them.

**About alerts:** an unusual reading is an anomaly alert for a human to review. It is not proof that a motor has failed and is not a validated remaining-useful-life prediction.

## 9. View logs if something is not working

Run these commands from the project root:

Show all service status:
```bash
docker compose ps
```

Show recent logs from all services:
```bash
docker compose logs --tail=100
```

Watch API logs:
```bash
docker compose logs -f api
```

Watch frontend logs:
```bash
docker compose logs -f frontend
```

Watch database logs:
```bash
docker compose logs -f db
```

Press **Ctrl + C** to stop watching logs. This does not stop the containers.

## 10. Stop the app and start it again

To stop the running services but keep your saved local database and uploaded documents:

```bash
docker compose down
```

To start again later:

```bash
docker compose up -d
```

To rebuild after project code changes:

```bash
docker compose up --build -d
```

**Do not run `docker compose down -v` casually.** The `-v` option deletes the local database and named data volumes, including stored knowledge documents. Use it only if you intentionally want to erase your local demo data and start fresh.

## 11. Common problems and simple fixes

### A. 'docker' is not recognized / command not found
Docker Desktop or Docker Engine is not installed, or the terminal was opened before installation. Install Docker, start it, close and reopen VS Code, then try `docker --version`.

### B. Docker Desktop says the engine is stopped
Open Docker Desktop and wait for it to finish starting. On Windows, follow Docker's WSL 2 setup prompts and restart if requested.

### C. Port 5173 or 8000 is already in use
Another program is using the port. Close that program if you recognise it, then retry. Do not randomly change ports without updating the frontend API configuration.

### D. The app page opens but shows an API/network error
Check that the API is healthy:

```bash
docker compose ps
docker compose logs --tail=100 api
```

Also open http://localhost:8000/ready. If it is not ready, read the error in the response and API logs.

### E. Database is still starting
Wait a minute, then run `docker compose ps` again. If it remains unhealthy, inspect:

```bash
docker compose logs --tail=100 db
```

### F. Build or download fails
Check your internet connection, ensure Docker Desktop is running, and retry:

```bash
docker compose up --build -d
```

### G. Login or registration does not work
Check API logs and the browser page again. For more detail, open the API documentation at http://localhost:8000/docs. Do not post passwords, tokens or the contents of `.env` when asking for help.

### H. How do I reset everything?
Only if you are happy to erase all local test data:

```bash
docker compose down -v
docker compose up --build -d
```

This permanently removes local Docker volumes used by this project. It is not a normal stop/start command.

## 12. What is included and what is not

Included in the local app:
- React web interface.
- FastAPI backend.
- PostgreSQL database with pgvector support.
- Local MQTT broker for development.
- Background workers for telemetry, document ingestion and maintenance workflows.
- Local RAG retrieval mode that does not require a paid AI key.

Not included in a normal local run:
- A real factory connection or live motor/pump data.
- Production HTTPS, public hosting or cloud deployment.
- A validated industrial failure prediction model.
- Automatic control of machines, PLCs or equipment.
- Encrypted off-site backups or a production disaster-recovery setup.

The OPC UA integration is read-only by design. Do not connect this demo to real operational technology unless the plant's OT/security team has reviewed and approved the endpoint, credentials, network access and data mapping. Never use this app to issue machine-control commands.

## 13. Quick checklist

Before you finish, confirm:

- [ ] Git, VS Code and Docker are installed.
- [ ] Docker Desktop is running.
- [ ] The project folder is open in VS Code.
- [ ] `.env` was copied from `.env.example`.
- [ ] `docker compose up --build -d` completed.
- [ ] `docker compose ps` shows the services running/healthy.
- [ ] http://localhost:5173 opens.
- [ ] You created a local test account.
- [ ] You tried a test equipment item or sample telemetry.
- [ ] You know `docker compose down` stops the app without deleting saved data.

## Help and project links

- GitHub repository: https://github.com/Suhail154/plantpulse-ai
- README and developer notes: https://github.com/Suhail154/plantpulse-ai#readme
- Local smoke-test checklist: https://github.com/Suhail154/plantpulse-ai/blob/main/docs/LOCAL_SMOKE_TEST.md

**You are now running PlantPulse AI locally on your own computer.**