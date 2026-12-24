# mrseq-env's part of the notebook server's configuration: tells the mrseq
# kernel the session's URL, so %tensorboard opens through jupyter-server-proxy
# instead of at the browser's own localhost.
import sys

_ext = "/opt/mrseq-env/server_ext"
if _ext not in sys.path:
    sys.path.append(_ext)

c.ServerApp.jpserver_extensions.update({"mrseq_env_base_url": True})  # noqa: F821
