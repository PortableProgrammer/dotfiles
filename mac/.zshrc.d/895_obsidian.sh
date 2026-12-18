# ─── Obsidian vault defaults ─────────────────────────────────────────────────
# Applies resources/obsidian/ to every vault, when Obsidian's vault list or the
# defaults have changed since the last run. bin/obsidian-defaults.sh has the
# rules. It runs in the background because a vault in iCloud can be slow to read;
# anything that went wrong is shown by the next shell.
() {
    local repo="${1:A:h:h:h}" state="${XDG_STATE_HOME:-$HOME/.local/state}"
    local registry="$HOME/Library/Application Support/obsidian/obsidian.json"
    local stamp="$state/obsidian-defaults.json" errors="$state/obsidian-defaults.err"
    local f

    [[ -f "$registry" && -x "$repo/bin/obsidian-defaults.sh" ]] || return 0
    [[ -s "$errors" ]] && cat "$errors"

    for f in "$registry" "$repo"/resources/obsidian/*.json; do
        if [[ ! -e "$stamp" || "$f" -nt "$stamp" ]]; then   # zsh's -nt is false if $stamp is missing
            mkdir -p "$state"
            "$repo/bin/obsidian-defaults.sh" >/dev/null 2>"$errors" </dev/null &!
            return 0
        fi
    done
} "${(%):-%x}"
