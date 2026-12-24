#!/usr/bin/env python3
"""Open tractography in the NiiVue viewer, and never show wrong or no data
without saying so.

    patch_niivue.py <folder jupyterlab-niivue is installed in>

jupyterlab-niivue 0.5.0 draws tractograms but does not tell JupyterLab, so a
double-click ends in "not UTF-8 encoded". And four of its failures mislead:

- A DICOM whole-slide image is drawn as a stack of its tiles, which looks like
  a volume. It is refused; other files of the same folder still open.
- CIFTI data added to a surface is laid out in file order, ignoring the vertex
  numbers in the file: a scrambled map that looks like data. It is refused.
- A tractogram too large for the graphics card leaves an empty tile, because
  the failed upload is not checked. It is now an error on the tile.
- The error page takes the file's name for HTML. It is now shown as text.

The wheel holds built JavaScript only, in two copies. The build stops if
upstream changes the text this replaces.
"""
import sys
from pathlib import Path

TRACTS = [(".trk", "TrackVis Tractogram"), (".tck", "MRtrix Tractogram"),
          (".trx", "TRX Tractogram"), (".tt.gz", "DSI Studio Tractogram")]
TYPES = "".join(f'"{ext[1:]}",' for ext, _ in TRACTS)
FILE_TYPES = "".join(f'{{name:"{ext[1:]}",displayName:"{label}",extensions:["{ext}"],'
                     'mimeTypes:["application/octet-stream"]},' for ext, label in TRACTS)
IN_DIALOG = "".join(f'||t.endsWith("{ext}")' for ext, _ in TRACTS)

EXTENSION = [  # (old, new, count) in the JupyterLab half
    ('"qsphere","mnc"', f'"qsphere",{TYPES}"mnc"', 1),
    ('{name:"mnc",', FILE_TYPES + '{name:"mnc",', 1),
    # The Add Image and the Overlay dialog.
    ('t.endsWith(".gii")', 't.endsWith(".gii")' + IN_DIALOG, 2),
    ("<p>${e}</p>", "<p></p>", 1),
    ('this.node.innerHTML="",this.node.appendChild(t)',
     't.querySelector("p").textContent=e,this.node.innerHTML="",this.node.appendChild(t)', 1),
]

CIFTI = ("This viewer cannot place CIFTI data on a surface correctly. "
         "In a notebook, ipyniivue can (NiiVue().load_meshes with layers).")
SLIDE = ("This DICOM file is a whole-slide image. This viewer would show its tiles as a stack, not the slide. "
         "In a notebook on dermdesktop, jupyter-islide opens some of these slides.")
# Whole Slide Microscopy and Confocal Microscopy Tiled Pyramidal, by the class
# in the header after the 128-byte preamble. With one frame (a label or an overview) there is no stack.
IS_SLIDE = (r'(A=>(A=new TextDecoder("latin1").decode(A.data?.slice(128,65536)),'
            r'/\x02\0\x02\0UI\x1e\x001\.2\.840\.10008\.5\.1\.4\.1\.1\.77\.1\.[69]/.test(A)&&!/\(\0\x08\0IS[\x02-\x0c]\0 *0*1 *(?!\d)/.test(A)))')
VIEWER = [  # in the viewer
    # Every DICOM file passes here, alone or with its folder.
    ("a=g.map((A,e)=>({data:Mg(I[e]),name:A})),n=await SZ(a);",
     f"s=g.map((A,e)=>({{data:Mg(I[e]),name:A}})),l={IS_SLIDE},a=s.filter(A=>!l(A)),c=s.find(l);"
     f'if(c&&!a.length)throw Error("{SLIDE}");'
     f'if(c)window.postMessage({{type:"addImage",body:{{uri:c.name,loadError:"{SLIDE}"}}}});'
     "const n=await SZ(a);", 1),
    # Every layer that is read from a file, by CIFTI's intent codes, 3000 to 3099.
    ("throw Error(`${t}: an RGB volume has no scalar per voxel`);",
     "throw Error(`${t}: an RGB volume has no scalar per voxel`);"
     f'if(Math.floor(g.intent_code/100)===30)throw Error("{CIFTI}");', 1),
    # A saved document can hold a layer's values without the file: go by the name.
    ("if(!i.data)continue;let A=Wh(",
     "if(!i.data)continue;if(/\\.[dp](scalar|tseries|label|conn)\\.nii/i.test(i.name??i.url))"
     f'throw Error("{CIFTI}");let A=Wh(', 1),
    # A mesh that fails is only logged, in two places; the tile would show no reason.
    ("H.error(`Failed to load mesh: ${i}`,e)", 'if(/CIFTI/.test(e.message))throw e;H.error(`Failed to load mesh: ${i}`,e)', 1),
    ("H.warn(`Failed to load mesh ${A.name??A.url}:`,e)",
     'if(/CIFTI/.test(e.message))throw e;H.warn(`Failed to load mesh ${A.name??A.url}:`,e)', 1),
    # An added layer that fails is not even logged there.
    ("A.isColorbarVisible=!0,await A.addMeshLayer(0,", "A.isColorbarVisible=!0;const l=await A.addMeshLayer(0,", 1),
    ("calMax:g.calMax});const a=A.meshes[0].layers.length-1;",
     "calMax:g.calMax}).catch(A=>A);if(l instanceof Error){A.loadError=l.message;return}"
     "const a=A.meshes[0].layers.length-1;", 1),
    # Asking for the error waits for the upload, so only after a large one.
    ("A.bindBuffer(A.ARRAY_BUFFER,I),A.bufferData(A.ARRAY_BUFFER,i,A.STATIC_DRAW);let a=Yi.get(A);",
     "A.bindBuffer(A.ARRAY_BUFFER,I);const s=i.byteLength>2**28;if(s)while(A.getError());A.bufferData(A.ARRAY_BUFFER,i,A.STATIC_DRAW);"
     'if(s&&A.getError())throw A.bindVertexArray(null),Error("This file is too large to display: it needs "+'
     '(i.byteLength/2**30).toFixed(1)+" GB of graphics memory in one piece. Open a subset, such as one bundle '
     'or fewer streamlines.");let a=Yi.get(A);', 1),
]


def edit(path, edits):
    text = path.read_text(encoding="utf-8")
    for old, new, count in edits:
        if text.count(old) != count:
            raise SystemExit(f"patch_niivue: expected {old!r} {count} time(s) in {path}, found {text.count(old)}")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def main(lib):
    for static in (lib / "share/jupyter/labextensions/@niivue/jupyter/static",
                   lib / "jupyterlab_niivue/labextension/static"):
        chunks = [p for p in static.glob("*.js") if '"Niivue Viewer"' in p.read_text(encoding="utf-8")]
        if len(chunks) != 1:
            raise SystemExit(f"patch_niivue: expected one chunk that registers the viewer in {static}, found {chunks}")
        edit(chunks[0], EXTENSION)
        edit(static / "niivue/index.js", VIEWER)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
