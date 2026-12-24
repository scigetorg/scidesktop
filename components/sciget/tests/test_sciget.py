"""sciget lists x86_64 tools on arm64 only where they can run."""
PROBE = "/opt/scidesktop/x86_64-probe"
CONTAINERS = "/cvmfs/neurodesk.ardc.edu.au/containers/"


def test_x86_64_tools_follow_the_machine(session):
    listed = "x86_64" in session.out("sciget config get arch_arm64", login=False)
    if session.exec("test", "-e", PROBE).returncode:
        assert not listed, "an image for x86_64 changed arch_arm64"
        return
    runs = session.sh(f"[ \"$(timeout -k 1 5 {PROBE})\" = x86_64 ] && [ -n \"$(timeout -k 1 12 find {CONTAINERS}"
                      " -mindepth 2 -maxdepth 2 -type d -regextype posix-extended -regex '.*/([^/_][^/]*_[^/]+_[^/]+)/\\1\\.simg' -print -quit)\" ]",
                      login=False).returncode == 0
    assert listed == runs, session.logs()[-2000:]
    assert f"[sciget] x86_64 tools run on this arm64 machine: {str(runs).lower()}" in session.logs()
