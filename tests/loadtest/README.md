# Load test (demo branch)

[Locust](https://locust.io) plays class games against the API: log in, start a game, send GPS,
confirm arrival, upload a sign photo, read the leaderboard. The photo route is the one under
test (EasyOCR on CPU, no OCR queue yet, so every upload competes for the same CPUs).

- `seed_users.py`: adds students to the "JAPN 101 Demo" class and writes their emails as a CSV.
- `locustfile.py`: `StudentUser` (continuous play) and `SimultaneousUploadUser` (one photo each,
  all at the same moment).

## Setup

1. On the load generator, a different machine from the server:
   `pip install locust pillow` (locust is not a backend requirement; Pillow is only for the
   synthetic signs).
2. Real sign photos in a folder (JPEG/PNG), for example the `docs/ocr-spike.md` set plus a few
   that don't match. Without `PHOTO_DIR` the test sends synthetic signs, which OCR reads much
   faster than real photos, so the times look better than they are (a warning is printed).
3. Server `.env` (restart the api container after changing it):

   ```
   LOAD_DEMO_DATA=true
   # one entrance for every location: one ping, then arrival is confirmed
   DEMO_ENTRANCE=49.9405283,-119.3955117
   ```

   Without `DEMO_ENTRANCE` the test still works: it tries the demo entrances in turn.
4. Rate limits (per minute). The defaults suit the 50-player and 10-upload runs. For the ramp-up
   run, and to measure the server rather than the limiter, add:

   ```
   PHOTO_UPLOADS_PER_USER=1000
   GLOBAL_RATE_LIMIT=100000
   LOGIN_ATTEMPTS_PER_IP=100000
   ```

   (defaults: 10, 120, 100; the limiter is in memory, so restart resets its counts.)
5. Start only the database and the api, so `demo-games` doesn't play the ten demo games during
   the test (it also uses the OCR):

   ```
   docker compose up -d --build db api
   ```

   If `demo-games` or `scheduler` ran earlier, wait until `docker compose logs demo-games` shows
   it finished.
6. Optional, to match the 4 vCPU / 8 GB target (the Docker VM needs at least that much), put
   the limits in an override file at the repo root, `docker-compose.loadtest.yml` (not
   committed):

   ```
   services:
     api:
       cpuset: "0-3"
       mem_limit: 8g
       memswap_limit: 8g
   ```

   and start with `docker compose -f docker-compose.yml -f docker-compose.loadtest.yml up -d db api`.
   Pin cores with `cpuset` rather than `--cpus`: with `--cpus 4` torch still sees every core and
   starts that many threads per read, which makes OCR slower than on a real 4-core server.
   `docker update` limits are lost whenever the container is recreated, so use the file.

## Seed

From the repo root. The script is read from stdin because `tests/` is not in the image; it
imports the app's own code, so it must run inside the container. Safe to run again.

```
docker compose exec -T api python - --count 300 < tests/loadtest/seed_users.py > tests/loadtest/users.csv
```

Passwords are `Demo1234`. `users.csv` and `results/` in this folder are git-ignored. On Windows,
run this in a WSL shell: PowerShell can't redirect a file into a command and writes UTF-16. The class, teacher and locations come from `load-demo-data`. If the
api started with `LOAD_DEMO_DATA=false`, add `-e LOAD_DEMO_DATA=true` after `exec`.

## Run

Set the folder once: `export PHOTO_DIR=~/signs` (`USERS_CSV` defaults to `users.csv` in this folder). Replace `<host>` with the
server. Drop `--headless` and the three flags after `--host` to use the web UI
(http://localhost:8089) instead; name the user class in the command either way.

**1. 50 normal players** (3 to 10 s between steps):

```
locust -f tests/loadtest/locustfile.py StudentUser --host http://<host>:8000 \
  --users 50 --spawn-rate 1 --run-time 10m --headless --csv tests/loadtest/results/normal
```

**2. Simultaneous uploads** (N users get to Stage 2, then upload at the same moment; try 5, 10,
20, 50):

```
SIMULTANEOUS_USERS=10 locust -f tests/loadtest/locustfile.py SimultaneousUploadUser \
  --host http://<host>:8000 --users 10 --spawn-rate 2 --run-time 5m --headless --csv tests/loadtest/results/burst10
```

**3. Ramp-up until failure** (one new player every 2 s, needs the relaxed limits above; stop the
run when the photo p95 passes 6 s or errors appear):

```
locust -f tests/loadtest/locustfile.py StudentUser --host http://<host>:8000 \
  --users 300 --spawn-rate 0.5 --run-time 15m --headless --csv tests/loadtest/results/ramp
```

`--users` can't exceed the rows of `users.csv`: seed at least as many as you run.

## What to watch

- Requests are named in the report: `photo upload (real)` or `photo upload (synthetic)`, apart
  from `ping`, `confirm-arrival`, `current-location`, `leaderboard`, `login`, `start game`.
- Failures are named `<status> <error code>`, e.g. `503 OCR_BUSY` or `429 RATE_LIMITED`. There is
  no OCR queue, so expect slower photos first; `OCR_BUSY` only comes after a read passes 120 s.
- On the server: `docker stats` (CPU near 400% and memory near the limit), and after the run
  `docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' $(docker compose ps -q api)`.
- The first photo times include EasyOCR warm-up (about 4 s on a 16-core machine); compare the
  steady state.

## Pass criteria

- Photo upload p95 under 6 s with 50 players (design target about 10 requests/s).
- Failures near zero: no 5xx, no `OCR_BUSY`, no timeouts. `429` means a limit was too low for
  the test, not that the server failed.
- The server is not killed or restarted.
