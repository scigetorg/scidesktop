"""jupyterlab-seqeyes opens Pulseq .seq files from the home in SeqEyes, under
the nested URL JupyterHub serves the session at. test/browser-smoke.sh draws
them, and tries hostile, broken, empty, binary and very large ones."""
from harness.viewer import ViewerChecks


class TestJupyterlabSeqeyes(ViewerChecks):
    component, extension = "jupyterlab-seqeyes", "jupyterlab-seqeyes"
