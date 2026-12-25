"""Give the mrseq kernel the session's URL, which only the running notebook
server knows: its kernel.json builds TENSORBOARD_PROXY_URL from it."""
import os


def _jupyter_server_extension_points():
    return [{"module": "mrseq_env_base_url"}]


def _load_jupyter_server_extension(server_app):
    os.environ["SCIDESKTOP_BASE_URL"] = server_app.base_url
