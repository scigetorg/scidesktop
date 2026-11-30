# Julia + KomaMRI environment for interactive bash shells.
export JULIA_DEPOT_PATH="${JULIA_DEPOT_PATH:-${HOME:-/tmp}/.julia:/opt/julia/depot:}"
export JULIA_LOAD_PATH="${JULIA_LOAD_PATH:-@:@v#.#:/opt/julia/env:@stdlib}"
