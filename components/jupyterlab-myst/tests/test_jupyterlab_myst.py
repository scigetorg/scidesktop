"""jupyterlab-myst in an assembled image: enabled labextension (without
compatibility warnings), MySTNotebookNotary server extension, RISE exposure,
and the anchored heading/navigation patch in the built bundle."""
import json
import re

from harness.probes import http


def test_labextension_and_server_extension_enabled(session):
    labs = session.sh("jupyter labextension list 2>&1", user=None, login=False).stdout
    assert re.search(r"jupyterlab-myst .*enabled.*OK", labs), labs
    assert not re.search(r"jupyterlab-myst .*not compatible", labs), labs

    logs = session.logs()
    assert re.search(r"jupyterlab_myst\s*\|\s*extension was successfully loaded", logs), logs[-2000:]


def test_jupyterlab_and_rise_offer_myst_extension(session):
    code, lab_page = http(session, "/lab", timeout=15, user=None)
    assert code == "200" and '"name": "jupyterlab-myst"' in lab_page, f"HTTP {code}: {lab_page[-500:]}"

    nb = json.dumps({
        "cells": [{"cell_type": "markdown", "metadata": {"slideshow": {"slide_type": "slide"}}, "source": ["# Probe"]}],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    })
    probe_path = "/home/jovyan/.myst_rise_probe.ipynb"
    try:
        write = session.exec("/opt/conda/bin/python", "-c",
                             "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])",
                             probe_path, nb)
        assert write.returncode == 0, write.stderr
        code, rise_page = http(session, "/rise/.myst_rise_probe.ipynb", timeout=15, user=None)
        assert code == "200" and '"name": "jupyterlab-myst"' in rise_page, f"HTTP {code}: {rise_page[-500:]}"
    finally:
        session.exec("rm", "-f", probe_path)


def test_myst_notary_and_patched_bundle(session):
    probe = session.exec(
        "/opt/conda/bin/python",
        "-c",
        (
            "import pathlib, sys; "
            "sys.path.append('/opt/jupyterlab-myst/lib'); "
            "from jupyterlab_myst.notary import MySTNotebookNotary; "
            "import nbformat; "
            "n = MySTNotebookNotary(); "
            "nb_untrusted = nbformat.v4.new_notebook(cells=["
            "nbformat.v4.new_markdown_cell('# Hi', metadata={'user_expressions': [{'result': {'status': 'ok'}}]})"
            "]); "
            "assert n.check_cells(nb_untrusted) is False; "
            "nb_plain = nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell('# Hi')]); "
            "assert n.check_cells(nb_plain) is True; "
            "bundle = '\\n'.join(p.read_text(errors='ignore') for p in "
            "pathlib.Path('/usr/local/share/jupyter/labextensions/jupyterlab-myst/static').glob('*.js')); "
            "assert 'data-jupyter-id' in bundle; "
            "assert '.jp-NotebookPanel, .jp-MarkdownViewer, .reveal' in bundle; "
            "print('MYST_OK')"
        ),
        user=None,
    )
    assert probe.returncode == 0 and "MYST_OK" in probe.stdout, probe.stdout + probe.stderr
