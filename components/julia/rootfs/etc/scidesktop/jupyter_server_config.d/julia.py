# KomaUI proxy entry for JupyterLab: forwards /komaui/ to port 9384 (the port
# used by KomaUI in day2/simulation/setup.jl) behind the notebook server's
# login, so users can open KomaUI even when deployed behind a single-port
# JupyterHub ingress. KomaUI itself is started on demand by the user's Julia
# notebook; no background listener runs until then.
c.ServerProxy.servers.update({  # noqa: F821
    "komaui": {
        "port": 9384,
        "new_browser_tab": True,
        "launcher_entry": {
            "enabled": True,
            "title": "KomaUI",
            "icon_path": "/opt/julia/komaui.svg",
            "category": "MR Sequence Development",
        },
    }
})
