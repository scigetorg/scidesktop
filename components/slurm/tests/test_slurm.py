"""The session's Slurm queue (components/slurm).

Sessions run the way a JupyterHub pod does: as the notebook user, with no
added capability, under CPU and memory limits. A batch job must run to
completion; nothing may listen beyond loopback but the notebook server.
"""
import re

JOB = r"""
cat > job.sh <<"JOB"
#!/bin/bash
echo "user=$(id -un) cpus=${SLURM_CPUS_ON_NODE}"
srun --ntasks=1 echo step-ran
JOB
job="$(sbatch --parsable --output=/tmp/job-%j.out job.sh)" || exit 1
for _ in $(seq 90); do
    state="$(scontrol show job "${job}" | grep -o "JobState=[A-Z]*")"
    case "${state}" in JobState=COMPLETED|JobState=FAILED|JobState=CANCELLED) break ;; esac
    sleep 1
done
echo "${state}"; cat "/tmp/job-${job}.out"
"""

# Ports listening on anything but loopback, from /proc: the image has no ss.
EXTERNAL_PORTS = """python3 -c "
ports = set()
for f in ('/proc/net/tcp', '/proc/net/tcp6'):
    for line in open(f).readlines()[1:]:
        p = line.split()
        addr, port = p[1].split(':')
        if p[3] == '0A' and addr not in ('0100007F', '00000000000000000000000001000000'):
            ports.add(int(port, 16))
print(' '.join(str(p) for p in sorted(ports)))" """


def both(s, script):
    """The script's stdout and stderr together, as the user's shell shows them."""
    return s.out(f"{{\n{script}\n}} 2>&1")


def daemon_owners(s, columns="user="):
    return s.out(f"ps -o {columns} -C slurmctld,slurmd | sort -u | tr -s ' '", user="root", login=False).strip()


def test_capped_session_runs_jobs_and_stops_cleanly(new_session):
    s = new_session(cpus=2, memory="2g")
    s.out("/opt/slurm/bin/slurm-session wait")

    # The queue is the container's size, less the session's reserve, and the
    # daemons run as the notebook user.
    assert both(s, 'sinfo -h -o "%P %c %m %T"') == "scidesktop* 2 1536 idle"
    assert daemon_owners(s) == "jovyan"
    assert re.search(r"^CapEff:\s+0000000000000000$", s.out("cat /proc/1/status", login=False), re.M)

    assert both(s, JOB).splitlines() == ["JobState=COMPLETED", "user=jovyan cpus=1", "step-ran"]
    # --quiet: the second job may find the first one's CPUs not yet free, and
    # srun then says that it waits. It still prints errors.
    assert both(s, "srun --ntasks=1 --cpus-per-task=2 nproc --all >/dev/null"
                   " && srun --quiet --ntasks=1 echo interactive") \
        == "interactive"

    assert s.out(EXTERNAL_PORTS, login=False) == "8888"
    assert s.out('stat -c "%U %a" /run/slurm/conf/slurm.key', login=False) == "jovyan 600"

    # A stop ends the daemons in order, within Docker's default grace period.
    assert s.stop() == 0
    assert "[slurm] stopped" in s.logs().splitlines()

    # The same container started again has a queue again, and no stale state.
    s.start()
    s.out("/opt/slurm/bin/slurm-session wait")
    assert both(s, JOB).splitlines()[0] == "JobState=COMPLETED"


def test_root_start_with_another_uid(new_session):
    """A deployment that starts as root and changes the user ID at start: the
    queue and its jobs still belong to the notebook user. CHOWN_HOME gives
    that user the image's home, as a mounted home would be theirs."""
    s = new_session(user="root", env={"NB_UID": "1234", "CHOWN_HOME": "yes"})
    s.out("/opt/slurm/bin/slurm-session wait")
    assert both(s, JOB).splitlines()[:2] == ["JobState=COMPLETED", "user=jovyan cpus=1"]
    assert daemon_owners(s, "user=,uid=") == "jovyan 1234"


def test_off_on_request(new_session):
    s = new_session(env={"SCIDESKTOP_SLURM": "no"})
    assert not any(line.startswith("[slurm]") for line in s.logs().splitlines())
    assert s.sh("pgrep -x slurmctld", user="root", login=False).returncode == 1
