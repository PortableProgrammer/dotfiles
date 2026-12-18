# Allow aliases to be sudo'd
alias sudo='sudo '

# Make ls a little more friendly
alias la='ls -AgGvLhNp --group-directories-first'

# Powerlevel10k is a git clone that nothing else updates: not OMZ, not brew, not
# apt. Never fails, so it can't cut an update chain short.
_update_p10k() {
    local dir="${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/themes/powerlevel10k"
    [[ -d "$dir/.git" ]] || return 0
    echo -e "\nPowerlevel10k Update:\n"
    git -C "$dir" pull --ff-only || true
}

# Create a single update alias that will do all the things
# OMZ runs LAST: `omz update` ends by `exec`-ing a fresh shell when it pulls a new
# version (lib/cli.zsh), replacing this process — anything after it is skipped.
# With it first (as before), an OMZ update silently aborted every apt step below.
alias update='echo -e "APT Update:\n" && sudo apt update -y && echo -e "\nAPT Full Upgrade:\n" && sudo apt full-upgrade -y && echo -e "\nAPT Autoremove:\n" && sudo apt autoremove -y && echo -e "\nAPT Clean:\n" && sudo apt clean -y; _update_p10k; echo -e "\nOMZ Update:\n" && omz update'

# Can't ever remember ncdu, so alias it up a bit
# Also sudo it
alias treesize='sudo ncdu --color dark -x'

# Fastfetch is the new neofetch
alias neofetch='fastfetch'

# Print each PATH entry on a separate line
alias path='echo -e ${PATH//:/\\n}'

# Cause less to always:
## R: look for color codes
## F: quit automatically if the file fits on one screen
## s: squeeze consecutive blank lines into a single blank line
## M: very verbose prompt
alias less='less -RFs'