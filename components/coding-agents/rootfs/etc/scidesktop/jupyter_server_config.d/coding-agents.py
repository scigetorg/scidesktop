# The agent a new Jupyter AI chat has selected. Jupyter AI's own default,
# Jupyternaut, is not installed, and a message sent with no agent selected
# gets no answer. The user can select another agent in each chat.
c.PersonaManager.default_persona_id = (  # noqa: F821
    "jupyter-ai-personas::jupyter_ai_acp_client::OpenCodeAcpPersona"
)
