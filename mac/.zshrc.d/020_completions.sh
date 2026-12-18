# Completion folders have to be on fpath before Oh My Zsh (100_main.sh) runs
# compinit. Adding one later means running compinit a second time.
[[ -d ~/.docker/completions ]] && fpath=(~/.docker/completions $fpath)
