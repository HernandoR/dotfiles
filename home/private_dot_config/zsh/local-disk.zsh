# ~/.config/zsh/local-disk.zsh — keep Python's hot paths on local disk (managed
# by chezmoi). Sourced by ~/.zshenv AFTER ~/.jc_env.sh, on purpose: the jcc
# devpod injects UV_CACHE_DIR and UV_PYTHON_INSTALL_DIR on /fsx (Lustre), and
# this is the one place we overrule the platform.
#
# Why: Python imports are a stat() storm, and a stat() on Lustre costs
# ~100-1300us against ~1.5us locally. Measured 2026-11-13 on the mewtant devpod,
# mldatakit's 12.8k tests: `pytest --collect-only` 163s with venv + interpreter
# + uv cache on /fsx, 33s with them local, 18s with the pycache local too; the
# pre-push gate 524s -> 342s.
#
# What moves (all under $HOME, which is the container's overlay disk):
#   UV_CACHE_DIR           ~/.cache/uv                  wheels; same fs as the venvs,
#                                                      so uv hardlinks, never copies
#   UV_PYTHON_INSTALL_DIR  ~/.local/share/uv/python     uv-managed interpreters + stdlib
#   UV_LOCAL_VENV_ROOT     ~/.cache/venvs               project venvs, via the uv shim
#                                                      (~/.local/share/dotfiles/shims/uv)
#   PYTHONPYCACHEPREFIX    ~/.cache/pycache             .pyc for every source tree,
#                                                      the /fsx repos included
#
# The cost: local disk here is the container's, wiped when the pod is
# recreated. The next `uv sync`/`uv run` rebuilds a project's venv (~1 min with
# a cold cache), and the first import of each module recompiles once.
#
# Linux only: macOS homes are local already and BSD stat has another syntax.
[[ $OSTYPE == linux* ]] || return 0

# Only move things if the target really is local; if $HOME/.cache is itself on a
# network filesystem there is nowhere better to go, so leave the env alone.
_ld_cache="${XDG_CACHE_HOME:-$HOME/.cache}"
[[ -d $_ld_cache ]] || mkdir -p "$_ld_cache" 2>/dev/null
case "$(stat -f -c %T "$_ld_cache" 2>/dev/null)" in
  lustre|nfs|nfs4|cifs|smb2|fuse*) unset _ld_cache; return 0 ;;
esac

export UV_CACHE_DIR="$_ld_cache/uv"
export UV_PYTHON_INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/uv/python"
export UV_LOCAL_VENV_ROOT="$_ld_cache/venvs"
export PYTHONPYCACHEPREFIX="$_ld_cache/pycache"
# The Claude desktop app starts Claude Code with PYTHONDONTWRITEBYTECODE=1 (to
# keep __pycache__ out of repos). With the prefix above no .pyc lands in a repo,
# and without bytecode every run recompiles the whole source tree per process.
unset PYTHONDONTWRITEBYTECODE
unset _ld_cache
