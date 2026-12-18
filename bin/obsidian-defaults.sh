#!/usr/bin/env bash
set -uo pipefail

# ─── obsidian-defaults.sh ────────────────────────────────────────────────────
# Gives every Obsidian vault on this Mac the settings in resources/obsidian/.
# Obsidian has no user-wide defaults: each vault starts from its built-in ones.
#
# For each default, in each vault Obsidian has registered:
#   - the vault has no value          → set it
#   - the vault still has the value
#     this script last saw as default → update it (you changed the default)
#   - anything else                   → yours; leave it alone
#
# That is safe because Obsidian writes a key whenever you choose a value, even
# one equal to its own default, so a missing key was never chosen. It also
# reloads both files when they change on disk, so open vaults pick this up
# without a restart. (Both read from the 1.15.1 source.)
#
# Not symlinks: Obsidian's docs warn that sharing files under .obsidian that way
# "has a high chance of corrupting your settings".
#
# Only add settings every vault should share, and only ones that differ from
# Obsidian's built-in defaults. Link format and attachment folder are
# deliberately per vault: homelab uses Markdown links because GitHub renders it,
# claude-ops uses wikilinks because agents read it from disk.
#
# Usage: obsidian-defaults.sh [--dry-run]
# Runs from install.sh, and from 895_obsidian.sh when the vault list changes.

DEFAULTS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../resources/obsidian" && pwd)"
REGISTRY="$HOME/Library/Application Support/obsidian/obsidian.json"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/obsidian-defaults.json"

DRY_RUN=0
[[ "${1:-}" == --dry-run ]] && DRY_RUN=1

info() { printf '\033[1;34m[obsidian]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[obsidian]\033[0m %s\n' "$*" >&2; }

[[ -f "$REGISTRY" ]] || exit 0   # Obsidian has never run here
command -v jq &>/dev/null || { warn "jq not found; vault defaults not applied"; exit 1; }

state='{}'
if [[ -f "$STATE" ]]; then
    state="$(jq -ce 'objects' "$STATE" 2>/dev/null)" || state='{}'
fi
failed=0

# Prints the vault's file merged with our defaults. Fails if it isn't valid JSON.
merge() {   # <vault> <app|appearance> <settings file>
    local current='{}'
    if [[ -f "$3" ]]; then current="$(jq -ce 'objects' "$3" 2>/dev/null)" || return 1; fi
    jq -n --argjson cur "$current" --argjson state "$state" --arg vault "$1" --arg name "$2" \
        --slurpfile def "$DEFAULTS/$2.json" '
        ($state[$vault][$name] // {}) as $last
        | reduce ($def[0] | to_entries[]) as {$key, $value} ($cur;
            if (has($key) | not) or (($last | has($key)) and .[$key] == $last[$key])
            then .[$key] = $value else . end)'
}

while IFS= read -r -d '' vault; do
    [[ -d "$vault" ]] || continue   # moved, deleted, or on an unmounted disk
    config="$vault/.obsidian"

    # Both files have to be readable before either is touched.
    if ! app="$(merge "$vault" app "$config/app.json")" ||
       ! appearance="$(merge "$vault" appearance "$config/appearance.json")"; then
        warn "$vault: settings aren't valid JSON; skipped"
        failed=1
        continue
    fi

    # The theme goes first, so it exists by the time Obsidian reloads.
    theme="$(jq -r '.cssTheme // ""' <<<"$appearance")"
    if [[ -n "$theme" && -d "$DEFAULTS/themes/$theme" && ! -d "$config/themes/$theme" ]]; then
        info "$vault: add theme $theme"
        if (( ! DRY_RUN )); then
            mkdir -p "$config/themes" && cp -R "$DEFAULTS/themes/$theme" "$config/themes/" ||
                { warn "$vault: couldn't copy the theme"; failed=1; continue; }
        fi
    fi

    for name in app appearance; do
        file="$config/$name.json"
        merged="${!name}"
        before='{}'
        [[ -f "$file" ]] && before="$(<"$file")"
        changes="$(jq -rn --argjson a "$before" --argjson b "$merged" \
            '[$b | to_entries[] | . as {$key, $value} | select(($a | has($key) | not) or $a[$key] != $value) | "\($key)=\($value)"] | join(", ")')" ||
            { warn "$vault: couldn't compare $name.json"; failed=1; continue; }
        if [[ -n "$changes" ]]; then
            info "$vault: $name.json: $changes"
            if (( ! DRY_RUN )); then
                # Same formatting as Obsidian: two spaces, no final newline.
                mkdir -p "$config" && printf '%s' "$merged" > "$file" ||
                    { warn "$vault: couldn't write $name.json"; failed=1; continue; }
            fi
        fi
        # Remember which keys are at our default, so a later change can follow.
        state="$(jq -c --argjson m "$merged" --arg vault "$vault" --arg name "$name" \
            --slurpfile def "$DEFAULTS/$name.json" \
            '.[$vault][$name] = ($def[0] | with_entries(select($m[.key] == .value)))' <<<"$state")"
    done
done < <(jq -j '.vaults // {} | .[] | .path + "\u0000"' "$REGISTRY")

if (( ! DRY_RUN )); then
    mkdir -p "$(dirname "$STATE")" && printf '%s\n' "$state" > "$STATE"
fi
exit "$failed"
