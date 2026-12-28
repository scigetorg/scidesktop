"""The base session end to end: the full checks (test/contract.py surfaces).

Asserts the things that break silently: the desktop route serving is not the
same as the desktop rendering, and a missing package usually shows up as a
blank screen rather than a build failure.

Checks that only read run on the shared session. The desktop runs in a
container of its own (2 GB of shared memory), whose last tests restart it and
kill its X server. CVMFS modes, JupyterHub spawn, application launches and Apptainer
under relaxed security each start their own containers.

SMOKE_APPTAINER=0 skips the Apptainer run, which pulls SMOKE_ALPINE
(default alpine:3.22, from a Docker Hub mirror); SMOKE_BUILD=1 also builds a container
in a privileged one.
"""
import json
import os
import re
import shutil
import tempfile
import time
import uuid

import pytest
from harness.probes import external_ports, http
from harness.session import NB_USER, Session, docker

# Pinned alpine:3.22 multi-arch digest (Apptainer rejects tag+digest together).
# From a mirror: Docker Hub rate-limits the ARM runners, which pull anonymously.
ALPINE = os.environ.get("SMOKE_ALPINE") or "mirror.gcr.io/library/alpine@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f"
WARNING = "/tmp/.scidesktop-containers-unavailable"
ANSI = re.compile(r"\x1b\[[0-9;]*m")

# The X client prelude: Selkies' python-xlib, the desktop's root window.
XPY = """import sys, os, selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, display as xd
d = xd.Display(':20'); r = d.screen().root
"""


def until(test, tries, pause):
    """test() until it holds, `tries` times `pause` seconds apart; its last value."""
    for _ in range(tries):
        value = test()
        if value:
            return value
        time.sleep(pause)
    return value


def succeeds(s, script, what, **options):
    """Asserts the bash script exits 0, showing what it printed if not."""
    run = s.sh(script, **options)
    assert run.returncode == 0, f"{what}: {run.stdout}{run.stderr}".rstrip()


# --- On the shared session -------------------------------------------------

def test_server_extensions_reach_what_they_wrap(session):
    """jupyterlmod finds Lmod (through the start-up hook's environment),
    jupyterlab-git finds git."""
    _, body = http(session, "/module/system")
    assert "lmod" in body.lower(), f"jupyterlmod finds Lmod (got: {body[:80]})"
    _, body = http(session, "/git/settings")
    assert re.search(r'"gitVersion": *"[0-9]', body), f"jupyterlab-git finds git (got: {body[:80]})"


def test_login_shell_has_module_and_sciget_data(session):
    module = session.sh("type -t module")
    assert "function" in module.stdout, f"module available: {module.stdout}{module.stderr}"
    data_dirs = session.out('echo "${XDG_DATA_DIRS}"')
    assert "/opt/sciget" in data_dirs.split(":"), f"/opt/sciget not in XDG_DATA_DIRS={data_dirs}"


@pytest.mark.parametrize("mode", ["-ic", "-lic"])
def test_interactive_shell_is_clean(session, mode):
    """Interactive shells, login (JupyterLab terminal) and not (desktop
    terminal), start without warnings and have module, ml, mamba and ll. The
    containers-unavailable warning, where it applies, is not a warning here."""
    run = session.exec("bash", mode, "type -t module >/dev/null && type -t ml >/dev/null"
                       " && type -t mamba >/dev/null && type ll >/dev/null && echo SHELL_OK")
    warning = set(session.exec("cat", WARNING).stdout.splitlines())
    lines = [line for line in ANSI.sub("", run.stderr + run.stdout).splitlines()
             if "cannot set terminal process group" not in line and "no job control" not in line
             and line not in warning]
    assert "\n".join(lines).rstrip("\n") == "SHELL_OK"


def flavour_version(s):
    flavour = s.exec("printenv", "SCIDESKTOP_FLAVOUR").stdout.strip()
    version = s.exec("printenv", "SCIDESKTOP_VERSION").stdout.strip()
    return flavour, f"{flavour}-{version}" if version else flavour


def test_prompt_with_an_empty_home(session):
    """Even with an empty mounted home (no ~/.bashrc), interactive bash has
    `ll` and `<flavour>-<version>:\\w$ ` without username or pod hostname."""
    flavour, label = flavour_version(session)
    run = session.exec("bash", "-lic", r"""
        empty=$(mktemp -d)
        trap "rm -rf \"${empty}\"" EXIT
        HOME="${empty}" bash -lic 'type ll >/dev/null && printf "%s" "$PS1"' 2>/dev/null
    """, env={"TERM": "dumb"})
    assert flavour, "SCIDESKTOP_FLAVOUR is not set"
    assert run.stdout == f"{label}:\\w\\$ "


OLD_HOME_PROMPT = r"""
    d=$(mktemp -d); trap "rm -rf \"${d}\"" EXIT
    cp /etc/skel/.profile "${d}/.profile"
    %s
    HOME="${d}" bash -lic 'eval "${PROMPT_COMMAND}"; printf "%%s" "$PS1"' 2>/dev/null
"""


def test_prompt_with_an_old_bashrc(session):
    """An existing home with an older unmodified Ubuntu ~/.bashrc still gets the
    flavour-version prompt (a one-shot PROMPT_COMMAND); a custom PS1 stays."""
    flavour, label = flavour_version(session)
    stock = session.exec("bash", "-c", OLD_HOME_PROMPT % r"""cat <<'EOF' > "${d}/.bashrc"
PS1='${debian_chroot:+($debian_chroot)}\u@\h:\w\$ '
EOF""", env={"TERM": "dumb"}).stdout
    custom = session.exec("bash", "-c", OLD_HOME_PROMPT % r"""printf "%s\n" 'PS1="my-prompt> "' > "${d}/.bashrc" """,
                          env={"TERM": "dumb"}).stdout
    assert flavour, "SCIDESKTOP_FLAVOUR is not set"
    assert (stock, custom) == (f"{label}:\\w\\$ ", "my-prompt> ")


def test_sciget_settings_and_startup_scripts(session):
    """sciget arrives configured from its system layer, with nothing copied
    into the home; which catalog an image has is its catalog component's to
    check. Files component tests cannot check on the OS layer, which has no
    Python: sciget's settings are valid JSON (sciget ignores a malformed file)
    and the startup scripts parse."""
    run = session.sh("""sciget catalog list >/dev/null && [ ! -e ~/.config/sciget/catalogs.json ] \
        && sciget config get display_start_command | grep -q /opt/scidesktop/start_desktop.sh""", login=False)
    assert run.returncode == 0, f"sciget settings from the system layer: {run.stdout}{run.stderr}"
    run = session.exec("python3", "-c", """
import ast, json
json.load(open("/etc/sciget/config.json"))
for f in ("/usr/local/bin/start-notebook.py", "/usr/local/bin/start-singleuser.py"):
    ast.parse(open(f).read())
""")
    assert run.returncode == 0, run.stderr


def test_version_manifest_complete(session):
    """Every base component's manifest entry is present and readable by the user."""
    run = session.exec("python3", "-c", """
import glob, json, sys
names = {p.split("/")[-1][:-5] for p in glob.glob("/opt/scidesktop/manifest.d/*.json")}
[json.load(open(p)) for p in glob.glob("/opt/scidesktop/manifest.d/*.json")]
need = {"os-ubuntu", "startup", "jupyter-env", "selkies", "apptainer", "lmod", "sciget", "slurm", "launcher-links"}
sys.exit(0 if need <= names else f"missing: {need - names}")""")
    assert run.returncode == 0, run.stderr


def test_apptainer_and_its_fallbacks(session):
    """Apptainer, and the pieces unprivileged builds fall back to (proot,
    mksquashfs, fakeroot). Apptainer ships with setuid off and uses user
    namespaces, as on the Kubernetes deployment. The server, and everything it
    starts, names the home for Apptainer."""
    succeeds(session, "apptainer --version", "apptainer runs")
    for path in ("/opt/apptainer/libexec/apptainer/bin/proot", "/opt/apptainer/libexec/apptainer/bin/mksquashfs"):
        assert session.exec("test", "-f", path).returncode == 0, f"{os.path.basename(path)} vendored"
    succeeds(session, "command -v fakeroot", "fakeroot present", login=False)
    setuid = session.exec("awk", "-F", " = ", "/^allow setuid = / { print $2; exit }",
                          "/opt/apptainer/etc/apptainer/apptainer.conf").stdout.strip()
    assert setuid == "no", f"apptainer setuid off by default (got {setuid or 'missing'})"
    environ = session.exec("sh", "-c", 'tr "\\0" "\\n" </proc/$(pgrep -o -f "jupyter-lab|jupyter lab")/environ').stdout
    assert f"APPTAINER_HOME=/home/{NB_USER}" in environ.splitlines()


def test_containers_unavailable_warning_where_userns_denied(session):
    """Where the notebook user cannot even create a user namespace, the
    warning must be there; the check against Apptainer itself is below."""
    if session.exec("unshare", "-U", "true").returncode == 0:
        return
    assert session.exec("test", "-e", WARNING).returncode == 0, f"no {WARNING} where user namespaces are denied"


def test_cvmfs_present(session):
    succeeds(session, "cvmfs2 --version", "cvmfs present")


def test_no_neurodesk_payload(session):
    """An image that copies a neurodesk-* component holds that component's
    /opt/neurodesk-* folder, which rule I1 accounts for; nothing else of the
    lineage belongs in any image."""
    stray = session.out("""
        for path in /opt/neurodesk* /neurocommand /cvmfs/neurodesk*; do
            [ -e "${path}" ] || continue
            [ -e "/opt/scidesktop/manifest.d/${path#/opt/}.json" ] || echo "${path}"
        done
        if [ -e /opt/nf-neuro ] && [ ! -e /opt/scidesktop/manifest.d/neurodesk-compat.json ]; then
            echo /opt/nf-neuro
        fi
        if [ -e /opt/neuroimaging-env ] && [ ! -e /opt/scidesktop/manifest.d/neuroimaging-env.json ]; then
            echo /opt/neuroimaging-env
        fi""", login=False)
    assert stray == ""


# --- The desktop, in a container of its own --------------------------------

@pytest.fixture(scope="module")
def desktop_container(ref):
    s = Session(ref, shm_size="2g")
    try:
        yield s.run()
    finally:
        s.remove()


@pytest.fixture(scope="module")
def desktop(desktop_container):
    """The container with its desktop session running: the route starts it."""
    code = desktop_route(desktop_container)
    assert code == "200", f"desktop route serves (HTTP {code})"
    assert desktop_container.exec("pgrep", "-x", "Xvfb").returncode == 0, "Xvfb running"
    return desktop_container


@pytest.fixture(scope="module")
def selkies_py(desktop_container):
    """Selkies' interpreter, read from its launcher, so the checks run wherever
    Selkies is installed."""
    return desktop_container.out('head -1 "$(readlink -f "$(command -v selkies)")" | sed "s/^#! *//"',
                                 login=False) or "python3"


def desktop_route(s, timeout=180):
    return http(s, "/desktop/", timeout=timeout)[0]


def audio_ok(s):
    """PipeWire has an output for Selkies to capture."""
    run = s.sh("XDG_RUNTIME_DIR=/tmp/runtime-$(id -u) wpctl inspect @DEFAULT_AUDIO_SINK@", login=False)
    return "node.name" in run.stdout


def framebuffer(s, selkies_py):
    """Real pixels: a desktop that fails to draw still serves HTTP."""
    return s.exec(selkies_py, "-c", XPY + """
from collections import Counter
g = r.get_geometry()
data = r.get_image(0, 0, min(g.width, 400), min(g.height, 300), 2, 0xffffffff).data
if isinstance(data, str): data = data.encode('latin-1')
px = [tuple(data[i:i+3]) for i in range(0, 4*400, 4)]
top, count = Counter(px).most_common(1)[0]
print(f'geometry {g.width}x{g.height} dominant {top} n={count}')
sys.exit(0 if g.width > 0 else 1)""")


def session_back(s, selkies_py):
    """'yes', or why the desktop session is not back."""
    for proc in ("Xvfb", "icewm", "pipewire", "wireplumber", "pipewire-pulse"):
        if not until(lambda: s.exec("pgrep", "-x", proc).returncode == 0, 100, 0.1):
            return f"no ({proc} not running)"
    if not until(lambda: audio_ok(s), 50, 0.1):
        return "no (no audio output)"
    if framebuffer(s, selkies_py).returncode:
        return "no (framebuffer unreadable)"
    return "yes"


def test_desktop_route_serves_and_stays_on_loopback(desktop_container):
    """The route spawns Selkies, so it is slow the first time; Selkies must
    stay on loopback."""
    assert desktop_route(desktop_container) == "200"
    assert external_ports(desktop_container) == "8888"


def test_desktop_session_is_up(desktop):
    for proc in ("Xvfb", "icewm-session", "icewm", "xsettingsd", "pipewire", "wireplumber", "pipewire-pulse"):
        assert desktop.exec("pgrep", "-x", proc).returncode == 0, f"{proc} running"
    succeeds(desktop, 'test -S "${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}/pulse/native"', "pulseaudio socket up",
             login=False)
    assert audio_ok(desktop), "no default audio sink (wpctl inspect @DEFAULT_AUDIO_SINK@)"
    resources = desktop.exec("xrdb", "-query").stdout
    assert re.search(r"^Xcursor.size:\s*24$", resources, re.M), resources


def test_taskbar_follows_dpi(desktop, selkies_py):
    """A 2x browser: Selkies sets Xft.dpi 192, and IceWM's taskbar grows with
    it (read from the work area IceWM leaves beside it), then shrinks back."""
    run = desktop.exec(selkies_py, "-c", XPY + """
import subprocess, time
a = d.intern_atom('_NET_WORKAREA')
def taskbar(test):
    for _ in range(100):
        p = r.get_full_property(a, X.AnyPropertyType)
        h = r.get_geometry().height - p.value[3] if p else None
        if h is not None and test(h):
            break
        time.sleep(0.1)
    return h
def dpi(v): subprocess.run(['xrdb', '-merge'], input=f'Xft.dpi: {v}\\n', text=True, check=True)
small = taskbar(lambda h: h > 0)
dpi(192); big = taskbar(lambda h: h > small)
dpi(96); back = taskbar(lambda h: h == small)
print(f'taskbar {small} px at 96 DPI, {big} px at 192, {back} px back at 96')
sys.exit(0 if small and big > small and back == small else 1)""")
    assert run.returncode == 0, run.stdout + run.stderr


def test_closing_a_window_sends_no_ping(desktop, selkies_py):
    """IceWM can miss a program's answer to its ping, and then covers the
    program's "Save changes?" question with a "Kill Client" dialog. It sends
    the ping before the close request."""
    run = desktop.exec(selkies_py, "-c", XPY + """
import time
from Xlib.protocol import event
atom = d.intern_atom
ping, delete = atom('_NET_WM_PING'), atom('WM_DELETE_WINDOW')
w = r.create_window(0, 0, 300, 200, 0, X.CopyFromParent)
w.set_wm_name('close test')
w.set_wm_protocols([delete, ping])
w.map()
def wait(test):
    end = time.monotonic() + 10
    while not test() and time.monotonic() < end:
        time.sleep(0.1)
    return test()
def managed():
    p = r.get_full_property(atom('_NET_CLIENT_LIST'), X.AnyPropertyType)
    return p is not None and w.id in p.value
if not wait(managed):
    sys.exit('IceWM does not manage the window')
r.send_event(event.ClientMessage(window=w, client_type=atom('_NET_CLOSE_WINDOW'), data=(32, [X.CurrentTime, 2, 0, 0, 0])),
             event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
got = []
def closed():
    while d.pending_events():
        e = d.next_event()
        if e.type == X.ClientMessage and e.data[1][0] in (ping, delete):
            got.append(e.data[1][0])
    return delete in got
wait(closed)
print('messages:', [d.get_atom_name(a) for a in got])
sys.exit(0 if got == [delete] else 1)""")
    assert run.returncode == 0, run.stdout + run.stderr


TOOLBAR = XPY + r"""
import re, sys, time
from collections import Counter
from Xlib import error as xerror
tb_icons = []
for line in open('/etc/X11/icewm/toolbar'):
    m = re.match(r'^prog\s+"([^"]+)"\s+(\S+)\s+(.+)$', line.strip())
    if m:
        tb_icons.append((m.group(1), m.group(2), m.group(3)))
missing_files = [f'{n}:{p}' for n, p, _ in tb_icons if not (p.startswith('/') and os.path.isfile(p) and os.path.getsize(p) > 0)]
if missing_files:
    print('missing toolbar icon files:', ', '.join(missing_files))
    sys.exit(1)
expected = [n for n, _, _ in tb_icons]
depth = r.get_geometry().depth
bpp = next((fmt.bits_per_pixel for fmt in d.display.info.pixmap_formats if fmt.depth == depth), 32)
stride = max(1, bpp // 8)
def pixels_of(win):
    g = win.get_geometry()
    if g.width <= 0 or g.height <= 0:
        return []
    pt = r.translate_coords(win, 0, 0)
    raw = r.get_image(pt.x, pt.y, g.width, g.height, X.ZPixmap, 0xffffffff).data
    if isinstance(raw, str):
        raw = raw.encode('latin-1')
    return [raw[i:i+min(3, stride)] for i in range(0, len(raw), stride)]
def find_win(w, name):
    if w.get_wm_name() == name:
        return w
    for c in w.query_tree().children:
        res = find_win(c, name)
        if res:
            return res
    return None
diff_counts = {}
for _ in range(50):
    try:
        tb = find_win(r, 'IceToolbar')
        pane = find_win(r, 'TaskPane')
        if tb is not None and pane is not None:
            pane_px = pixels_of(pane)
            if not pane_px:
                time.sleep(0.1)
                continue
            bg = Counter(pane_px).most_common(1)[0][0]
            cur = {}
            for btn in tb.query_tree().children:
                name = btn.get_wm_name()
                px = pixels_of(btn)
                if not px:
                    continue
                cur[name] = sum(1 for p in px if p != bg)
            diff_counts = cur
            if expected and all(diff_counts.get(n, 0) >= 64 for n in expected):
                break
    except xerror.XError:
        pass
    time.sleep(0.1)
blank = [n for n in expected if diff_counts.get(n, 0) < 64]
print('toolbar buttons:', ', '.join(f'{n}={diff_counts.get(n, 0)} icon px' for n in expected))
sys.exit(0 if expected and 'Terminal' in expected and not blank else 1)
"""


def test_toolbar_icons_render(desktop, selkies_py):
    """Every IceWM toolbar launcher (Terminal and Files among them) has an
    icon file and draws pixels that differ from the empty taskbar."""
    run = desktop.exec(selkies_py, "-c", TOOLBAR)
    assert run.returncode == 0, run.stdout + run.stderr


TERMINAL = r"""
import os, sys, time, selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, XK, display as xd, error as xerror
from Xlib.ext import xtest

mod_dir, out_file = sys.argv[1], sys.argv[2]
d = xd.Display(":20")
r = d.screen().root
cl_atom = d.intern_atom("_NET_CLIENT_LIST")
active_atom = d.intern_atom("_NET_ACTIVE_WINDOW")

def find_win(w, name):
    if w.get_wm_name() == name:
        return w
    for c in w.query_tree().children:
        res = find_win(c, name)
        if res:
            return res
    return None

def clients():
    p = r.get_full_property(cl_atom, X.AnyPropertyType)
    return list(p.value) if p else []

before = set(clients())
btn = find_win(r, "Terminal")
assert btn is not None, "Terminal toolbar button not found"
g = btn.get_geometry()
pt = r.translate_coords(btn, g.width // 2, g.height // 2)
xtest.fake_input(d, X.MotionNotify, x=pt.x, y=pt.y)
xtest.fake_input(d, X.ButtonPress, 1)
xtest.fake_input(d, X.ButtonRelease, 1)
d.sync()

term_wid = None
for _ in range(100):
    for wid in clients():
        if wid in before:
            continue
        try:
            cls = d.create_resource_object("window", wid).get_wm_class() or ()
        except xerror.XError:
            continue
        if any("xfce4-terminal" in c.lower() for c in cls):
            term_wid = wid
            break
    if term_wid is not None:
        break
    time.sleep(0.1)
assert term_wid is not None, "xfce4-terminal window did not open after clicking Terminal"

# Bash in xfce4-terminal initialises and the window takes focus.
term_win = d.create_resource_object("window", term_wid)
for _ in range(50):
    p = r.get_full_property(active_atom, X.AnyPropertyType)
    if p and p.value and p.value[0] == term_wid:
        break
    time.sleep(0.1)
time.sleep(1.5)

shift_kc = d.keysym_to_keycode(XK.XK_Shift_L)
SPECIAL = {
    "\n": XK.XK_Return, " ": XK.XK_space, "/": XK.XK_slash, ".": XK.XK_period,
    "-": XK.XK_minus, "_": XK.XK_underscore, ">": XK.XK_greater, ";": XK.XK_semicolon,
    "$": XK.XK_dollar, "=": XK.XK_equal, "\"": XK.XK_quotedbl,
}
def send_text(text):
    for ch in text:
        ks = SPECIAL.get(ch, XK.string_to_keysym(ch))
        codes = list(d.keysym_to_keycodes(ks))
        assert codes, f"no keycode for {ch!r} (keysym {ks})"
        kc, idx = codes[0]
        need_shift = (idx % 2 == 1)
        if need_shift:
            xtest.fake_input(d, X.KeyPress, shift_kc)
        xtest.fake_input(d, X.KeyPress, kc)
        xtest.fake_input(d, X.KeyRelease, kc)
        if need_shift:
            xtest.fake_input(d, X.KeyRelease, shift_kc)
    d.sync()

cmd = f"ml use {mod_dir}; ml load smokemod; printenv SCIDESKTOP_SMOKE_ML > {out_file}; exit\n"
send_text(cmd)

for _ in range(100):
    if os.path.exists(out_file) and os.path.getsize(out_file) > 0:
        break
    time.sleep(0.1)
assert os.path.exists(out_file), "command in clicked Terminal did not produce output"
val = open(out_file).read().strip()
assert val == "ml_ok", f"expected ml_ok, got {val!r}"
for _ in range(50):
    if term_wid not in clients():
        break
    time.sleep(0.1)
"""


def test_terminal_button_opens_bash_with_ml(desktop, selkies_py):
    """Clicking the Terminal taskbar button opens xfce4-terminal with an
    interactive bash where `ml` loads a module without CVMFS."""
    mod_dir = desktop.out("mktemp -d /tmp/smoke-mod.XXXXXX", login=False)
    try:
        desktop.out(f"""mkdir -p {mod_dir}/smokemod
            printf 'setenv("SCIDESKTOP_SMOKE_ML", "ml_ok")\\n' > {mod_dir}/smokemod/1.0.lua""", login=False)
        run = desktop.exec(selkies_py, "-c", TERMINAL, mod_dir, f"{mod_dir}/out")
        assert run.returncode == 0, run.stdout + run.stderr
    finally:
        desktop.sh(f"rm -rf {mod_dir}", login=False)


def test_framebuffer_and_encoders(desktop, selkies_py):
    """The framebuffer reads even when Selkies cannot encode it, so the
    encoders must import too. Encoder errors only appear once a client asks
    for a stream, so the log check is a backstop rather than proof."""
    run = framebuffer(desktop, selkies_py)
    assert run.returncode == 0, run.stdout + run.stderr
    run = desktop.exec(selkies_py, "-c", "import pixelflux, pcmflux")
    assert run.returncode == 0, f"encoders import: {run.stderr}"
    errors = [line for line in desktop.logs().splitlines()
              if re.search("failed to import|video pipeline did not start", line)]
    assert not errors, "\n".join(errors[-2:])


def apptainer_runs(s):
    """Whether Apptainer runs a container as the user, in a new sandbox each
    time; the log is left at /tmp/userns.log in the container."""
    return s.exec("bash", "-lc", """
        sb=$(mktemp -d -u /tmp/sb.XXXXXX)
        apptainer build --sandbox "${sb}" docker://${SMOKE_ALPINE} >/tmp/userns.log 2>&1 \
          && apptainer exec "${sb}" cat /etc/alpine-release 2>>/tmp/userns.log""",
                  env={"SMOKE_ALPINE": ALPINE}).returncode == 0


def warning_matches_apptainer(s, security):
    """The containers-unavailable warning is shown exactly where Apptainer cannot run."""
    runs = "yes" if apptainer_runs(s) else "no"
    warned = "yes" if s.exec("test", "-e", WARNING).returncode == 0 else "no"
    assert warned != runs, \
        f"containers-unavailable warning matches Apptainer ({security} security, runs: {runs}, warned: {warned})"


needs_apptainer_pull = pytest.mark.skipif((os.environ.get("SMOKE_APPTAINER") or "1") != "1",
                                          reason="SMOKE_APPTAINER=0")


@needs_apptainer_pull
def test_containers_warning_matches_apptainer_under_default_security(desktop_container):
    warning_matches_apptainer(desktop_container, "default")


def test_desktop_returns_after_a_container_restart(desktop, selkies_py):
    """A restart kills the session without cleanup and leaves its X socket behind."""
    docker("restart", desktop.name)
    desktop.wait()
    code = desktop_route(desktop)
    back = session_back(desktop, selkies_py)
    assert (code, back) == ("200", "yes"), f"HTTP {code}, session back: {back}"


def test_desktop_returns_after_its_x_server_dies(desktop, selkies_py):
    """When the X server dies in a running container (an out-of-memory kill,
    say), the session ends and Selkies' launcher starts a new one; the route
    answers once Selkies is back."""
    assert desktop.exec("pkill", "-x", "Xvfb").returncode == 0, "no Xvfb to kill"
    until(lambda: desktop.exec("pgrep", "-x", "pipewire").returncode != 0, 100, 0.1)
    back = session_back(desktop, selkies_py)
    for _ in range(30):
        code = desktop_route(desktop, timeout=60)
        if code == "200":
            break
        time.sleep(1)
    assert (code, back) == ("200", "yes"), f"HTTP {code}, session back: {back}"


# --- Containers started differently ----------------------------------------

@pytest.mark.parametrize("env_arg,expected,expected_mode", [
    ("SCIDESKTOP_CVMFS_MODE=disabled", None, "disabled"),
    ("SCIDESKTOP_CVMFS_MODE=external", r"^\[cvmfs\] (using mounted /cvmfs:|/cvmfs is empty;)", "external"),
    ("SCIDESKTOP_CVMFS_MODE=internal", r"^\[cvmfs\] (internal mode needs root|no /dev/fuse|internal mode needs SCIDESKTOP_CVMFS_REPOSITORIES); skipping$", "internal"),
    ("CVMFS_DISABLE=false", r"^\[cvmfs\] (internal mode needs root|no /dev/fuse|internal mode needs SCIDESKTOP_CVMFS_REPOSITORIES); skipping$", "internal"),
    ("CVMFS_DISABLE=true", r"^\[cvmfs\] (using mounted /cvmfs:|/cvmfs is empty;)", "unset"),
])
def test_cvmfs_mode_reaches_the_command(ref, env_arg, expected, expected_mode):
    """Every CVMFS mode (and legacy CVMFS_DISABLE fallback) lets start.sh reach
    its command, exports the expected mode and default repos, and reports the
    decision it made. Disabled mode is silent."""
    name = f"sdtest-cvmfs-{uuid.uuid4().hex[:8]}"
    try:
        run = docker(
            "run", "--rm", "--name", name, "-e", env_arg, ref, "bash", "-lc",
            'echo scidesktop-smoke-command-ran; echo "MODE=${SCIDESKTOP_CVMFS_MODE:-unset}"; '
            'echo "REPOS=${SCIDESKTOP_CVMFS_REPOSITORIES:-unset}"',
            check=False, timeout=300,
        )
    finally:
        # A start that hangs outlives the killed docker client, and --rm with it.
        docker("rm", "-f", name, check=False)
    log = run.stdout + run.stderr
    lines = log.splitlines()
    assert run.returncode == 0 and "scidesktop-smoke-command-ran" in lines, log
    assert f"MODE={expected_mode}" in lines, log
    assert any(line.startswith("REPOS=") and "neurodesk.ardc.edu.au" in line and "software.eessi.io" in line
               for line in lines), log
    if expected:
        assert re.search(expected, log, re.M), log
    else:
        assert not re.search(r"^\[cvmfs\]", log, re.M), log


@pytest.mark.parametrize("env_args,expected", [
    (["-e", "SCIDESKTOP_KERNEL_RELEASE=7.0.14-linuxkit"], "UNDERLAY=1"),
    (["-e", "SCIDESKTOP_KERNEL_RELEASE=7.0.14-linuxkit", "-e", "APPTAINER_UNDERLAY=0"], "UNDERLAY=0"),
    (["-e", "SCIDESKTOP_KERNEL_RELEASE=7.0.14-linuxkit", "-e", "SINGULARITY_UNDERLAY=0"], "UNDERLAY=unset"),
    (["-e", "SCIDESKTOP_KERNEL_RELEASE=7.0.0-44-generic"], "UNDERLAY=unset"),
])
def test_apptainer_underlay_env_on_linuxkit(ref, env_args, expected):
    """start.sh exports APPTAINER_UNDERLAY=1 on LinuxKit kernels (Docker
    Desktop) while keeping explicit overrides and leaving non-LinuxKit kernels
    unset."""
    name = f"sdtest-underlay-{uuid.uuid4().hex[:8]}"
    try:
        run = docker(
            "run", "--rm", "--name", name, *env_args, ref, "sh", "-c",
            'echo "UNDERLAY=${APPTAINER_UNDERLAY:-unset}"',
            check=False, timeout=120,
        )
    finally:
        docker("rm", "-f", name, check=False)
    log = run.stdout + run.stderr
    assert run.returncode == 0 and expected in log.splitlines(), log


# The Hub of the stable Zero to JupyterHub chart (4.4.5 and 4.5.0), which the
# image's jupyterhub-singleuser has to match in major version.
HUB_VERSION = "5.5.5"

FAKE_HUB = f"HUB_VERSION = {HUB_VERSION!r}\n" + """import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("X-JupyterHub-Version", HUB_VERSION)
        self.end_headers()
        if self.path.rstrip("/") == "/hub/api":
            body = {"version": HUB_VERSION}
        else:
            body = {"name": "smoke", "admin": False, "kind": "user", "groups": [], "roles": [], "scopes": ["access:servers!server=smoke/"]}
        self.wfile.write(json.dumps(body).encode())
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 8081), H).serve_forever()"""

PAGE_CONFIG = ('{"disabledExtensions":{"@jupyterhub/jupyter-server-proxy":true,'
               '"@jupyterlab/apputils-extension:announcements":true},"neurodeskSupporter":"false"}')


@pytest.fixture
def hub_spawn(ref):
    """start-singleuser.py with the environment KubeSpawner gives it, in a
    home whose page_config.json disables jupyter-server-proxy. The server
    checks the Hub API before serving, so a stand-in answers that from a
    container sharing its network namespace."""
    s = Session(ref)
    name = s.name
    home = tempfile.mkdtemp()
    os.makedirs(f"{home}/.jupyter/labconfig")
    with open(f"{home}/.jupyter/labconfig/page_config.json", "w") as f:
        f.write(PAGE_CONFIG + "\n")
    for root, dirs, files in os.walk(home):
        for p in [root, *(os.path.join(root, f) for f in files)]:
            os.chmod(p, 0o777 if os.path.isdir(p) else 0o666)
    try:
        docker("run", "-d", "--name", f"{name}-hub", "--entrypoint", "/opt/conda/bin/python", ref, "-c", FAKE_HUB)
        env = {
            "JUPYTERHUB_API_TOKEN": "smoke", "JUPYTERHUB_API_URL": "http://127.0.0.1:8081/hub/api",
            "JUPYTERHUB_USER": "smoke", "JUPYTERHUB_CLIENT_ID": "jupyterhub-user-smoke",
            "JUPYTERHUB_SERVICE_PREFIX": "/user/smoke/", "JUPYTERHUB_BASE_URL": "/",
            "JUPYTERHUB_SERVICE_URL": "http://0.0.0.0:8888/user/smoke/",
            "JUPYTERHUB_OAUTH_CALLBACK_URL": "/user/smoke/oauth_callback",
            "JUPYTERHUB_OAUTH_ACCESS_SCOPES": '["access:servers!server=smoke/"]',
        }
        docker("run", "-d", "--name", name, "--network", f"container:{name}-hub", "-v", f"{home}:/home/jovyan",
               *(a for k, v in env.items() for a in ("-e", f"{k}={v}")), ref, "start-singleuser.py")
        yield s, home
    finally:
        docker("rm", "-f", name, f"{name}-hub", check=False)
        docker("run", "--rm", "-v", f"{home}:/su-home", "--entrypoint", "/bin/sh", ref,
               "-c", "find /su-home -mindepth 1 -delete", check=False)
        shutil.rmtree(home, ignore_errors=True)


def test_jupyterhub_spawn(hub_spawn):
    s, home = hub_spawn
    for _ in range(120):
        api = http(s, "/user/smoke/api", token=None)[0]
        if api == "200":
            break
        time.sleep(0.5)
    assert api == "200", f"singleuser server serves under its Hub prefix (HTTP {api})"
    assert http(s, "/user/smoke/lab", token=None)[0] == "302"

    # The running server's own version, and its verdict on the Hub's.
    headers = http(s, "/user/smoke/api", "-D", "-", "-o", "/dev/null", token=None)[1]
    served = re.search(r"^X-JupyterHub-Version: (\S+)", headers, re.M | re.I)
    assert served, f"no X-JupyterHub-Version from the single-user server: {headers}"
    assert served.group(1).split(".")[0] == HUB_VERSION.split(".")[0], \
        f"jupyterhub-singleuser {served.group(1)} does not match JupyterHub {HUB_VERSION}"
    warned = [line for line in s.logs().splitlines()
              if "jupyterhub-singleuser version" in line or "has no version header" in line]
    assert not warned, warned

    lab_code, lab = http(s, "/user/smoke/lab", token="smoke")
    config = re.search(r'<script id="jupyter-config-data" type="application/json">(.*?)</script>', lab, re.S)
    assert lab_code == "200" and config, f"missing jupyter-config-data (HTTP {lab_code})"
    config = json.loads(config.group(1))
    disabled = config.get("disabledExtensions", [])
    assert config.get("hubUser") == "smoke"
    assert "@jupyterhub/jupyter-server-proxy" not in disabled, disabled
    assert "@jupyterlab/apputils-extension:announcements" in disabled, disabled
    with open(f"{home}/.jupyter/labconfig/page_config.json") as f:
        assert f.read().rstrip("\n") == PAGE_CONFIG

    s.out("/opt/slurm/bin/slurm-session wait", login=False)
    assert "idle" in s.out("sinfo -h -o '%t'", login=False).splitlines()


@pytest.fixture(scope="module")
def app_session(ref):
    """A desktop entry in sciget's applications folder, mounted read-only."""
    apps = tempfile.mkdtemp()
    with open(f"{apps}/smoke-terminal.desktop", "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Smoke terminal\nExec=xfce4-terminal --disable-server --title=smoke-app\n")
    os.chmod(apps, 0o755)
    os.chmod(f"{apps}/smoke-terminal.desktop", 0o644)
    s = Session(ref, volumes=[f"{apps}:/opt/sciget/applications:ro"])
    try:
        yield s.run()
    finally:
        s.remove()
        shutil.rmtree(apps, ignore_errors=True)


def smoke_app_id(s):
    code, body = http(s, "/scidesktop/applications")
    assert code == "200", body[:400]
    app, = [a for a in json.loads(body)["apps"] if a["name"] == "Smoke terminal"]
    action, = app["variants"][0]["actions"]
    return action["id"]


def launch_application(s):
    return http(s, "/scidesktop/applications", "--json", json.dumps({"id": smoke_app_id(s)}), timeout=120)


def maximised(s):
    return len(re.findall(r"window 0x[0-9a-f]* maximised", s.logs()))


def desktop_app_log(s):
    return "\n".join([line for line in s.logs().splitlines() if re.search(r"desktop-app|\[desktop\]", line)][-5:])


def test_application_discovery_and_launch_require_authentication(app_session):
    for args in [(), ("--json", "{}")]:
        assert http(app_session, "/scidesktop/applications", *args, token=None)[0] in {"302", "401", "403"}
    assert http(app_session, "/scidesktop/applications/icons/datalad.png", token=None)[0] in {"302", "401", "403"}
    code, headers = http(app_session, "/scidesktop/applications/icons/datalad.png", "-D", "-", "-o", "/dev/null")
    assert code == "200" and "content-type: image/png" in headers.lower() and "x-content-type-options: nosniff" in headers.lower(), (code, headers)
    code, headers = http(app_session, "/scidesktop/applications/icons/napari.svg", "-D", "-", "-o", "/dev/null")
    assert code == "200" and "content-type: image/svg+xml" in headers.lower() and "content-security-policy: default-src 'none'; sandbox" in headers.lower(), (code, headers)
    assert http(app_session, "/scidesktop/applications/icons/index.json")[0] == "404"
    assert http(app_session, "/scidesktop/applications", "--json", '{"id":"bad"}')[0] == "400"
    unknown = json.dumps({"id": "d" + "0" * 64})
    assert http(app_session, "/scidesktop/applications", "--json", unknown)[0] == "409"
    assert smoke_app_id(app_session)
    _, servers = http(app_session, "/server-proxy/servers-info")
    assert '"app-smoke-terminal"' not in servers
    assert app_session.exec("pgrep", "-x", "Xvfb").returncode != 0


def test_application_starts_maximised_and_reopens(app_session):
    code, body = launch_application(app_session)
    assert code == "200", body
    until(lambda: maximised(app_session) >= 1, 60, 0.5)
    assert maximised(app_session) >= 1, desktop_app_log(app_session)
    code, body = launch_application(app_session)
    assert code == "200" and json.loads(body)["status"] == "raised", body


COVER_WINDOW = """
import sys, time
sys.path.insert(0, "/opt/scidesktop")
import desktop_app as app
d = app.xdisplay.Display(app.session_display())
root = d.screen().root
def active():
    value = root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), app.X.AnyPropertyType)
    return d.create_resource_object("window", value.value[0]).get_wm_name() if value and value.value[0] else None
def wait_active(title):
    end = time.monotonic() + 5
    while active() != title and time.monotonic() < end:
        time.sleep(0.02)
    return active() == title
if sys.argv[1] == "cover":
    for wid in app.client_list(d):
        if d.create_resource_object("window", wid).get_wm_name() == "smoke-cover":
            app.activate(d, wid)
    d.sync()
    sys.exit(not wait_active("smoke-cover"))
sys.exit(not wait_active("smoke-app"))
"""


def test_application_comes_to_the_front_when_started_again(app_session):
    """Every time: a lost request showed up in about one start in six."""
    if not maximised(app_session):
        launch_application(app_session)
        until(lambda: maximised(app_session) >= 1, 60, 0.5)
    app_id = smoke_app_id(app_session)

    def window(what):
        return app_session.exec("/opt/conda/bin/python", "-c", COVER_WINDOW, what)

    cover = app_session.exec("bash", "-lc", "DISPLAY=:20 setsid xfce4-terminal --disable-server --title=smoke-cover"
                             " -x sleep 600 </dev/null >/dev/null 2>&1 & echo $!").stdout.strip()
    try:
        until(lambda: window("cover").returncode == 0, 30, 0.5)
        for attempt in range(15):
            run = window("cover")
            assert run.returncode == 0, f"the other window did not cover it: {run.stderr[-1000:]}"
            code, body = http(app_session, "/scidesktop/applications", "--json", json.dumps({"id": app_id}))
            assert code == "200" and json.loads(body)["status"] == "raised", body
            run = window("raised")
            assert run.returncode == 0, f"start {attempt + 1} left the window covered {run.stderr[-1000:]}"
    finally:
        app_session.exec("kill", cover)


def test_application_after_a_container_restart(app_session):
    """The application launch is the first to find the stale session."""
    if not maximised(app_session):
        launch_application(app_session)
        until(lambda: maximised(app_session) >= 1, 60, 0.5)
    before = maximised(app_session)
    assert before >= 1, desktop_app_log(app_session)
    docker("restart", app_session.name)
    app_session.wait()
    code, body = launch_application(app_session)
    assert code == "200", body
    until(lambda: maximised(app_session) > before, 60, 0.5)
    assert maximised(app_session) > before, desktop_app_log(app_session)


@needs_apptainer_pull
def test_apptainer_runs_a_container_as_the_user(new_session):
    """The way the Kubernetes deployment runs pods: not privileged, no
    /dev/fuse, AppArmor and seccomp relaxed (the cluster's `notebook`
    AppArmor profile allows user namespaces and mounts)."""
    s = new_session(options=["--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined"])
    if not apptainer_runs(s):
        log = s.exec("tail", "-5", "/tmp/userns.log").stdout
        restrict = s.exec("cat", "/proc/sys/kernel/apparmor_restrict_unprivileged_userns").stdout.strip()
        raise AssertionError(f"apptainer runs a container as the user (user namespaces):\n{log}"
                             f"host: kernel {os.uname().release}, apparmor_restrict_unprivileged_userns={restrict}")
    warning_matches_apptainer(s, "relaxed")


@pytest.mark.skipif(os.environ.get("SMOKE_BUILD", "0") != "1", reason="SMOKE_BUILD=1 builds a container")
def test_apptainer_builds_a_container(ref):
    """Building needs user namespaces, which Docker denies to unprivileged
    containers on most hosts: root in a privileged container, as
    neurodesktop's own launcher runs."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    try:
        docker("run", "-d", "--name", name, "--privileged", ref, "sleep", "600")
        run = docker("exec", "-e", f"SMOKE_ALPINE={ALPINE}", "-u", "root", name, "bash", "-lc", """
            printf "Bootstrap: docker\\nFrom: ${SMOKE_ALPINE}\\n%%post\\n    echo ok > /marker\\n" > /tmp/t.def
            apptainer build --force /tmp/t.sif /tmp/t.def >/tmp/build.log 2>&1 \
              && apptainer exec /tmp/t.sif cat /marker | grep -q ok""", check=False, timeout=900)
        log = docker("exec", "-u", "root", name, "tail", "-5", "/tmp/build.log", check=False).stdout
        assert run.returncode == 0, log
    finally:
        docker("rm", "-f", name, check=False)
