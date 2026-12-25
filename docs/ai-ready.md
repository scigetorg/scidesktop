# AI Ready: the workshop image

`datadesktop` adds Intersect Australia's
[AI Ready workshop](https://github.com/IntersectAustralia/ai-ready-containers)
to scidesktop. Every session runs its own Airflow, MLflow and
PostgreSQL beside JupyterLab and the desktop. All of it comes from one
component, `components/ai-ready`, which the image copies
(see [images.md](images.md#optional-components)).

## Using a session

A session opens JupyterLab. Its launcher has **AI Ready Workshop**, **Airflow**
and **MLflow** tiles under **AI Ready**, beside the desktop's. Clicking
**AI Ready Workshop** opens the workshop start page at `<session>/ai-ready/`,
which links JupyterLab, MLflow, Apache Airflow and the desktop (each in a new
browser tab).

Airflow and MLflow start in the background and are ready about half a minute
after the session. Until then their pages show an error; reload them.

The workshop's files are in `~/ai-ready`:

| Folder | Content |
| --- | --- |
| `notebooks` | the workshop notebooks |
| `dags` | the Airflow pipelines; Airflow reads this folder |
| `src` | Python code the notebooks and pipelines share |
| `datasets` | the data they use |

A file is copied there at start only when it is missing, so your edits survive
restarts and image updates. To get the original of a file back, delete it and
restart the session.

The notebooks open with the **AI Ready (Python 3.12)** kernel, which has the
workshop's libraries. It can import the code in `~/ai-ready/src` from any
folder. Notebooks, terminals and Airflow tasks inherit `MLFLOW_TRACKING_URI`.
It is a SQLAlchemy URI for the session's PostgreSQL socket. Use the MLflow
client as usual and use `MLFLOW_EXTERNAL_URL` for browser links. The client
and the web interface share `~/.ai-ready/mlflow-artifacts` for local files.

The kernel's environment (`/opt/ai-ready/env`) is
part of the image and read-only. For other libraries, create your own
environment as the [README](../README.md) shows.

## What runs

| Service | Listens on | Reached at |
| --- | --- | --- |
| Workshop dashboard | Jupyter | `<session URL>/ai-ready/` |
| Airflow API, execution API and UI | `airflow.sock` | `<session URL>/airflow/` |
| Airflow scheduler, DAG processor, triggerer | nothing | through the Airflow UI |
| MLflow tracking server and gateway routes | `mlflow.sock` | `<session URL>/mlflow/` |
| PostgreSQL 15 | `.s.PGSQL.5432` | Airflow, MLflow and local tracking clients |

Airflow runs in its own Python environment (`/opt/ai-ready/airflow`), apart
from the notebook libraries. It runs one task at a time and one active run per
DAG, which bounds the memory the background services use. MLflow's job workers
(GenAI evaluation) are off for the same reason.

A supervisor starts the services from the start hook `40-ai-ready.sh` and logs
to the container log with the prefix `[ai-ready]`.

## Isolation

The start hook creates a directory under `/tmp` with mode `0700` and exports
its path as `AI_READY_RUNTIME`. All three Unix sockets are inside it. The
services run as the notebook user. Other processes running as that user can
also use the sockets.

Jupyter checks the session login before serving the dashboard or proxying a
browser request to Airflow or MLflow. The owner administers their own Airflow.
The scheduler and triggerer use the Airflow task SDK with an HTTPX transport
bound to `airflow.sock`. Task logs are read from files.

The database password and Airflow's keys are generated in each home at first
start. `PGPASSFILE` points to `~/.ai-ready/pgpass`, which holds the database
password for this session's socket.

## Persistence

Everything the services keep is in `~/.ai-ready`: the PostgreSQL data, Airflow's
state and logs, MLflow's artifacts and the generated credentials
(`credentials.json`, readable by the user only). Treat the folder as private
application data.

- Deleting `~/.ai-ready` resets Airflow and MLflow. The next start creates it
  again.
- Back up the whole home to keep the database and its credentials together.
- Use one session per home at a time. Two sessions on the same home would run
  two PostgreSQL servers on one data directory.
- The data directory belongs to PostgreSQL 15. A later major version cannot
  open it, so the component stays on 15 until a migration is written.

Each start migrates the Airflow database. The workshop's Airflow variables are
imported once; later starts keep what the user changed in the Airflow UI.

## Stopping and failures

When the container stops, the supervisor stops Airflow and MLflow first, then
PostgreSQL, and the notebook server waits for it. This took 3 to 8 seconds
when measured and is capped at 25. Kubernetes' default grace period of 30 seconds
is enough. Docker's default is 10 seconds; use `docker stop --time 40` to be
safe. A container that is killed instead loses nothing committed: PostgreSQL
recovers at the next start.

If a service exits, the supervisor stops the others and ends the notebook
server, so the failure shows in the container log and a restart brings
everything back. The log line starts with `[ai-ready] FAILED`. In a container
started as root the supervisor cannot end the notebook server; it logs that the
session needs a restart.

## Deploying

```python
c.KubeSpawner.image = "ghcr.io/scigetorg/datadesktop:<short-sha>"
c.KubeSpawner.environment = {"AI_READY_PUBLIC_ORIGIN": "https://hub.example.org"}
```

No `cmd` is needed: the image's own start command runs the services. Everything
in the [operator runbook](operator-runbook.md) applies as for scidesktop.

| Variable | Default | Purpose |
| --- | --- | --- |
| `AI_READY_PUBLIC_ORIGIN` | `http://127.0.0.1:8888` | The origin (scheme, host and port) users reach the Hub at. Airflow builds its links from it. MLflow accepts requests for this host only, and a browser's changes from this origin only: with the wrong value its pages load and saving in them fails with 403. |
| `JUPYTERHUB_SERVICE_PREFIX` | `/` | Set by JupyterHub. The services serve under this path. |

**Sizing.** CI tests a session at 2 CPUs and 4 GB, where the workshop's training
pipeline takes about two minutes. Limits are for the whole session, background
services included: idle, they hold about 1.1 GB. 8 GB and 4 CPUs leave room to train in a pipeline while
working in JupyterLab.

**Publishing.** CI publishes `ghcr.io/scigetorg/datadesktop` for amd64 and
arm64, tagged as scidesktop is, and mirrors newly published builds to
`quay.io/scigetorg/datadesktop` when `QUAY_ORG` is configured
(see [images.md](images.md#ci-and-publishing)). Any short-SHA tag that has
successfully mirrored can be pulled interchangeably from either registry for
`c.KubeSpawner.image` (older GHCR tags are not backfilled, and rolling tags
such as `latest` or `<YYYY-MM-DD>` can lag behind GHCR if a mirror fails or is
skipped). A new GHCR package starts private: make it public or give the cluster
a pull secret.

## Updating the workshop

The workshop's notebooks, pipelines and requirements come from one commit of the
upstream repository, `AI_READY_COMMIT` in `docker-bake.hcl`. Renovate proposes
new commits. After changing it, or a pin in `components/ai-ready`, run:

```sh
components/ai-ready/lock
```

The build refuses locks made for another commit. `prepare.py` in the component
makes two changes to the upstream content: it adds a model type to the
workshop's skops allow-list, and it points the notebooks at the `ai-ready`
kernel. It fails the build if upstream changes the code it patches.

Check an image with:

```sh
docker buildx bake datadesktop ai-ready-test
./test/image-smoke.sh datadesktop      # every check, or only the workshop's:
python3 -m pytest components --ref datadesktop --component ai-ready
```

The locks cover both architectures: a conda lock each, and pip locks whose
every package has an x86_64 and an aarch64 wheel. The build installs wheels
only, so a package without one fails the build on that architecture.
