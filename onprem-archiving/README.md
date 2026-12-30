# MongoDB Enterprise Advanced Hot / Cold Archive Demo

This local browser-led demonstration keeps operational events on one MongoDB shard and archives older immutable events to another. It uses synthetic data only. The database named `production` is local demonstration data, not a real production system.

## Start here

Requirements: Docker with Compose v2, a shell and a browser. On macOS, Docker Desktop must have enough resources for five steady-state containers.

```bash
./start.sh
```

Open <http://localhost:8080>. The app presents one primary action at a time. Stop without losing progress:

```bash
./stop.sh
```

For a presentation without a DDL wait, use **Prepare Steps 1–2 now** in the sidebar before the audience arrives. It performs the real `moveCollection` in advance and preserves its timestamped command, placement and elapsed-time evidence under **Review steps — Previous run**. Step 1 also prepares the Hot indexes, leaving only the empty Cold indexes to build immediately before the move.

> **Data deletion warning:** `./wipe.sh` permanently removes only this demo project's containers, network and named volumes after you type the exact project name. It never resets implicitly.

The cluster uses the official `mongodb/mongodb-enterprise-server:8.0.17-ubi9` image for every MongoDB process. All processes run the same pinned MongoDB Enterprise Advanced 8.0.17 patch version. The application pins Python 3.12.8 and every Python dependency. The image supports Linux amd64 and Apple Silicon through Docker's supported platform resolution.

## Topology and limitations

`cfg` (`rsConfig`), `hot1` (`rsHot`) and `cold1` (`rsCold`) are separate single-member replica sets with separate named volumes. `mongos` is the only database endpoint. The `web` container runs a FastAPI REST backend and serves a separate HTML/CSS/JavaScript frontend. One-shot `init` and `bootstrap` containers initialize the topology. The steady state is exactly five containers.

Only the UI (`127.0.0.1:8080`) and mongos (`127.0.0.1:27017`) are published. Connect Compass with `mongodb://localhost:27017`. Change ports by copying `.env.example` to `.env` and editing `WEB_PORT` or `MONGOS_PORT`.

Authentication is intentionally disabled for this isolated local lab. Single-member replica sets have no automatic failover, and majority acknowledgement provides no redundant copy. This is not a production topology. Backups and volume-loss recovery are outside the demo.

## Presenter guide

| Button | Talking point | Expected Hot / Cold |
|---|---|---:|
| 1 · Load initial events | Twelve deterministic events are operational on rsHot. | 12 / absent |
| 2 · Prepare Cold storage | Create both indexes, then run `moveCollection` once on the empty collection. | 12 / 0 |
| 3 · Preview eligible events | Strictly older than 72 hours means four eligible; the two cutoff events stay Hot. | 12 / 0 |
| 4 · Archive at T0 | Each two-record batch follows Copy → Verify → Remove from Hot. | 8 / 4 |
| 5 · Advance one day and add 2 events | Only the injected clock advances; both arrivals go to Hot. | 10 / 4 |
| 6 · Archive at T1 | January 7 is now eligible; January 8 remains Hot. | 8 / 6 |
| 7 · Compare queries | Recent C001 uses Hot only (4); full history unions and deduplicates (7). | 8 / 6 |
| 8 · Verify integrity | Fourteen distinct documents, exact content, original UUID and correct placement. | 8 / 6 |

Enable **Pause after first copy** at step 4 to show 12 Hot, 2 Cold and 12 distinct IDs. The job lock is released. Run a Full history query to show both source locations and deduplication, then Resume. The backend rechecks existing Cold copies before deleting their Hot originals.

Use **Review steps — Previous run** to show retained commands and evidence. **Repeat rotation** is safe and idempotent. Set the injected time from the CLI with `rotate --as-of T0|T1`; system clocks are never changed. Stop before a rotation simply with `./stop.sh`; stop waits for a safe batch boundary and preserves a paused copy.

## Commands

```bash
./poc.sh web        # start, same as ./start.sh
./poc.sh demo       # start, same as ./start.sh
./poc.sh status     # topology, FCV, shards, counts and retained state
./poc.sh test       # isolated functional tests
./poc.sh test-web   # isolated containerized browser acceptance test
./poc.sh down       # safe stop
./poc.sh reset      # guarded wipe
```

Direct diagnostics use the one-shot tools container, for example:

```bash
docker compose run --rm tools python -m archiver.cli status
docker compose run --rm tools python -m archiver.cli verify
```

Scheduling is deliberately disabled. A daily scheduler may invoke `python -m archiver.cli rotate --as-of ...` with the current UTC instant, provided it supplies an ISO-time extension to the CLI; do not enable scheduling during this presentation.

## Troubleshooting

- A startup timeout prints service status and recent logs without deleting data. `moveCollection` may take several minutes even for an empty collection; the default operation timeout is 30 minutes.
- If port 8080 or 27017 is occupied, set `WEB_PORT` or `MONGOS_PORT` in `.env`.
- If the historical query fails, the UI reports the failure and does not present partial Hot results as complete history.
- An incompatible primary shard, changed UUID, unexpected dataset, conflicting Cold payload or wrong placement stops the workflow with a specific error. Unverified Hot data is preserved.
