# KomaUI launcher tile and proxy entry for JupyterLab: starts KomaUI's Bonito
# web UI on demand on a loopback port allocated by jupyter-server-proxy and
# forwards <base_url>komaui/ behind the notebook server's login. Nothing runs
# at session start until the user opens the tile, and port 9384 stays free for
# notebook-driven KomaUI sessions (such as day2/simulation/setup.jl).
c.ServerProxy.servers.update({  # noqa: F821
    "komaui": {
        "command": ["/opt/julia/bin/komaui-server", "{port}", "{base_url}komaui"],
        "timeout": 120,
        "new_browser_tab": True,
        "launcher_entry": {
            "enabled": True,
            "path_info": "komaui/",
            "title": "KomaUI",
            "icon_path": "/opt/julia/komaui.svg",
            "category": "MR Sequence Development",
        },
    }
})
