#!/usr/bin/env bash
set -uo pipefail

# ─── rdp.sh ──────────────────────────────────────────────────────────────────
# Windows App has no default.rdp: every new connection starts full screen and
# without Retina. This applies our settings instead.
#
#   rdp <host>   open a host. Takes a short name from the inventory, a full
#                name or an IP address (an outage may take DNS with it)
#   rdp --sync   create or update a saved connection for every Windows host.
#                Names and groups are only set on new ones, so yours stick.
#                Windows App shows the changes after a restart
#
# The hosts and the admin account come from the private homelab checkout. This
# repo is public, so neither belongs here. Without the checkout, `rdp <host>`
# still works; it just can't complete short names or fill in the account.
#
# No password is ever stored; Windows App asks for it.

HOMELAB="${HOMELAB_DIR:-$HOME/Code/homelab}"
INVENTORY="$HOMELAB/ansible/inventory.yml"
SSH_KEYS="$HOMELAB/ansible/playbooks/roles/windows_ssh_keys/defaults/main.yml"
WINDOWS_APP="${WINDOWS_APP:-/Applications/Windows App.app/Contents/MacOS/Windows App}"

# The same settings twice: as Windows App's own options, and as .rdp properties.
# Windowed, Retina, scaled to fit, follows the window size; no printers or
# smart cards. The clipboard stays shared.
OPTIONS=(--fullscreen false --retina true --scaling true --dynamicdisplay true
         --redirectprinters false --redirectsmartcards false)
PROPERTIES=('screen mode id:i:1' 'forcehidpioptimizations:i:1' 'smart sizing:i:1'
            'dynamic resolution:i:1' 'redirectprinters:i:0' 'redirectsmartcards:i:0')

info() { printf '\033[1;34m[rdp]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[rdp]\033[0m %s\n' "$*" >&2; }

usage() { echo "Usage: rdp <host> | rdp --sync"; }

# Every host in the inventory's `windows` group, including its child groups.
inventory_hosts() {
    [[ -f "$INVENTORY" ]] || return 0
    yq -o=json '.' "$INVENTORY" | jq -r '
        . as $inv
        | def hosts($g): $inv[$g] // {} | ((.hosts // {}) | keys[]), ((.children // {}) | keys[] as $c | hosts($c));
        [hosts("windows")] | unique[]'
}

# The group a new connection goes in, from where the host sits in the inventory.
group_name() {   # <host>
    yq -o=json '.' "$INVENTORY" | jq -r --arg h "$1" '
        . as $inv
        | def has_host($g): $inv[$g] // {} | ((.hosts // {}) | has($h)) or any((.children // {}) | keys[]; has_host(.));
        if has_host("windows_active_directory") or has_host("windows_certificate_authority") then "Active Directory"
        elif has_host("hyper_v") then "Hyper-V Hosts"
        else "Other Windows" end'
}

# The account a person uses on the Windows hosts: the one with an SSH key that
# isn't Ansible's.
admin_account() {   # <domain>
    [[ -f "$SSH_KEYS" ]] || return 0
    local name
    name="$(yq -o=json '.windows_ssh_keys_user_keys' "$SSH_KEYS" |
        jq -r '[keys[] | select(. != "automation")] | if length == 1 then .[0] else empty end')"
    [[ -n "$name" && -n "$1" ]] && printf '%s@%s\n' "$name" "$1"
    return 0
}

windows_app() { "$WINDOWS_APP" --script "$@" 2>/dev/null </dev/null; }

# dc-01.example.test → DC-01, bighost-1.example.test → Bighost-1
display_name() {
    local short="${1%%.*}"
    local word="${short%%-*}"
    if (( ${#word} <= 2 )); then
        tr '[:lower:]' '[:upper:]' <<<"$short"
    else
        printf '%s%s\n' "$(tr '[:lower:]' '[:upper:]' <<<"${short:0:1}")" "${short:1}"
    fi
}

open_host() {
    local host="$1" hosts match account property uri
    hosts="$(inventory_hosts)"
    if [[ "$host" != *.* ]]; then
        match="$(awk -F. -v h="$(tr '[:upper:]' '[:lower:]' <<<"$host")" '$1 == h { print; exit }' <<<"$hosts")"
        [[ -n "$match" ]] || warn "$host isn't a Windows host in the homelab inventory; trying it as is"
        host="${match:-$host}"
    fi
    account="$(admin_account "$(sed -n '1s/^[^.]*\.//p' <<<"$hosts")")"

    local properties=("full address:s:$host" "${PROPERTIES[@]}")
    [[ -n "$account" ]] && properties+=("username:s:$account")
    uri="rdp://"
    for property in "${properties[@]}"; do
        # name:type:value → name=type:value, percent-encoded
        uri+="$(jq -rn --arg p "$property" '$p | capture("^(?<n>[^:]+):(?<v>.*)$") | "\(.n | @uri)=\(.v | @uri)&"')"
    done
    open "${uri%&}"
}

sync_hosts() {
    local hosts saved id address host account failed=0
    [[ -x "$WINDOWS_APP" ]] || { warn "Windows App isn't installed"; return 1; }
    hosts="$(inventory_hosts)"
    [[ -n "$hosts" ]] || { warn "no Windows hosts found in $INVENTORY"; return 1; }

    # Match on address, so connections made by hand are updated, not duplicated.
    saved=""
    while IFS= read -r id; do
        [[ -n "$id" ]] || continue
        address="$(windows_app bookmark export "$id" | sed -n 's/^full address:s://p')"
        saved+="$address $id"$'\n'
    done < <(windows_app bookmark list | sed -n 's/.*", //p')

    while IFS= read -r host; do
        id="$(awk -v h="$host" 'tolower($1) == h { print $2; exit }' <<<"$saved")"
        local extra=()
        if [[ -z "$id" ]]; then
            id="$(uuidgen)"
            extra=(--hostname "$host" --friendlyname "$(display_name "$host")"
                   --group "$(group_name "$host")")
        fi
        account="$(admin_account "${host#*.}")"
        [[ -n "$account" ]] && extra+=(--username "$account")
        windows_app bookmark write "$id" ${extra[@]+"${extra[@]}"} "${OPTIONS[@]}"

        # Windows App exits 0 even when it did nothing, so read it back.
        local result property missing=""
        result="$(windows_app bookmark export "$id")"
        for property in "full address:s:$host" "${PROPERTIES[@]}" ${account:+"username:s:$account"}; do
            grep -qixF -- "$property" <<<"$result" || missing+=" [$property]"
        done
        if [[ -z "$missing" ]]; then
            info "$host"
        else
            warn "$host: not applied:$missing"
            failed=1
        fi
    done <<<"$hosts"
    info "if Windows App is open, restart it to see the changes"
    return "$failed"
}

for tool in yq jq; do
    command -v "$tool" &>/dev/null || { warn "$tool not found"; exit 1; }
done
case "${1:-}" in
    --sync)    sync_hosts ;;
    -h|--help) usage ;;
    ''|-*)     usage >&2; exit 2 ;;
    *)         open_host "$1" ;;
esac
