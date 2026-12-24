"""Draw Altair charts in the OMOP kernel without asking a CDN for scripts.

Altair's default renderer loads Vega from cdn.jsdelivr.net. This one writes the
scripts from vl-convert into each chart's output, so a saved notebook still shows
its charts when it is opened again (Altair's "jupyter" renderer does not).

IPython calls draw_altair_chart only when a chart is displayed, so the kernel does
not import Altair at startup. A renderer the user enables by another name is kept.
"""
import functools

# Altair's own "inline" template declares its scripts' names globally, so only the
# first chart in a notebook is drawn. The function around them here prevents that.
# "<" is escaped so that "</script>" in a label or in the data does not end the script.
# The chart menu has no "Open in Vega Editor" unless the user asks for it, because it
# sends the chart and its data to vega.github.io.
TEMPLATE = r"""
<div id="{{ output_div }}"></div>
<script>(() => {
{{ vega_scripts }}
const options = {{ embed_options | replace("<", "\\u003c") }};
if (options.actions !== false) options.actions = { editor: false, ...options.actions };
vegaEmbed("#{{ output_div }}", {{ spec | replace("<", "\\u003c") }}, options).catch(console.error);
})();</script>
"""


@functools.cache
def offline_template():
    import jinja2
    import vl_convert
    from altair.vegalite.v6.display import VEGALITE_VERSION

    template = jinja2.Template(TEMPLATE)
    major_minor = ".".join(VEGALITE_VERSION.split(".")[:2])
    template.globals["vega_scripts"] = vl_convert.javascript_bundle(vl_version=major_minor)
    return template


def draw_altair_chart(chart):
    from altair import renderers

    if renderers.active != "default":
        return chart._repr_mimebundle_()
    options = {"template": offline_template(), **renderers.options}
    with renderers.enable("default", **options):
        return chart._repr_mimebundle_()


c = get_config()  # noqa: F821
c.MimeBundleFormatter.deferred_printers = {
    # The class every Altair chart inherits its display from.
    ("altair.vegalite.v6.api", "TopLevelMixin"): draw_altair_chart,
}
