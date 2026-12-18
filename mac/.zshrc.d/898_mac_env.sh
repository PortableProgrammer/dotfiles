# Define 1Password ssh-agent SOCK variable
export SSH_AUTH_SOCK=~/Library/Group\ Containers/2BUA8C4S2C.com.1password/t/agent.sock

# sops on macOS defaults to ~/Library/Application Support/sops/age/keys.txt;
# the age key lives at the XDG path, so point sops there explicitly
export SOPS_AGE_KEY_FILE=~/.config/sops/age/keys.txt

export PATH="$HOME/.local/bin:$PATH"

# Teleport's own completion (tsh --completion-script-zsh), inlined because asking
# tsh for it would cost a process on every shell start
_tsh() {
    local matches=($(${words[1]} --completion-bash "${(@)words[2,$CURRENT]}"))
    compadd -a matches
    if [[ $compstate[nmatches] -eq 0 && $words[$CURRENT] != -* ]]; then
        _files
    fi
}
compdef _tsh tsh
