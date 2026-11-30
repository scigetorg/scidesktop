# MR Sequence Development shell defaults for login shells.
# Tell Pulseq workshop helpers (day1/pulseq/tools/workshop_env.py and
# check_setup.py) to use the preinstalled mrseq environment directly rather
# than creating a duplicate .venv.
export WORKSHOP_NO_VENV="${WORKSHOP_NO_VENV:-1}"
