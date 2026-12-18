# ─── Terminal.app marks + copy last command ──────────────────────────────────
# Two independent pieces, both about getting "the last command and its output"
# out of Terminal.app:
#
#   1. Keeps Terminal's own marks alive under Powerlevel10k, so Edit > Marks and
#      Edit > Select Between Marks work. Use Select to Previous Mark (⇧⌘↑) to
#      include the command line itself; Select Between Marks (⇧⌘A) is
#      output-only by design.
#   2. ^X^Y copies exactly the last command and its output to the clipboard. The
#      native selection runs up to the cursor's row, so with a two-row prompt it
#      also picks up the first row of the current prompt; this doesn't.
#
# Why marks were missing (macOS 27.3, Terminal 2.15; read from its disassembly):
# a mark lives on a screen row, is set only by the Return keypress (there is no
# escape sequence for it), and is lost when the row is cleared. Return marks the
# cursor's row, the second row of our prompt. p10k's transient prompt then moves
# up to the first row and sends ESC[J, which clears every row below it, mark
# included. One-row prompts are unaffected, because ESC[J spares the mark on the
# row the cursor is on.
#
# The fix deletes the rows above the marked one (ESC[M moves rows along with
# their marks) just before p10k redraws. The marked row is then the one p10k
# draws the transient prompt on, and the screen ends up looking the same.

[[ "$TERM_PROGRAM" == Apple_Terminal ]] || return 0

# Sets REPLY to how many rows <text> takes up when it starts at column <col>.
# zle moves on to the next row as soon as one is exactly full, hence the +1.
_term_marks_rows() {
    REPLY=$(( ($2 + ${(m)#1}) / COLUMNS + 1 ))
}

# Sets REPLY to how many prompt rows sit above the one you type on.
_term_marks_prompt_rows() {
    local -a newlines=(${(M)POWERLEVEL9K_LEFT_PROMPT_ELEMENTS:#newline})
    REPLY=$#newlines
}

# p10k calls this when a command line is finished, before the transient redraw.
p10k-on-post-prompt() {
    emulate -L zsh
    # With any other setting p10k may not redraw, and deleting rows would show.
    [[ "$POWERLEVEL9K_TRANSIENT_PROMPT" == always && "$CONTEXT" == start ]] || return 0
    [[ "$POWERLEVEL9K_SHOW_RULER" != true ]] || return 0   # would be one more row

    local -a lines=("${(@f)LBUFFER}")
    # Anything but plain text (tabs, control characters) has a width we'd guess at.
    [[ "${(j::)lines}" == *[[:cntrl:]]* ]] && return 0

    # Rows above the one Terminal marked: the prompt's upper rows, plus any
    # earlier lines of a multi-line command. A wrapped line is marked on its
    # first row, so the cursor can be further down still.
    local REPLY
    _term_marks_prompt_rows
    local -i above=REPLY col=2 up i   # 2 = width of "❯ "
    # p10k's blank line between prompts is part of the prompt, except on the
    # first one and after a clear. It's there when this variable is unset.
    [[ "$POWERLEVEL9K_PROMPT_ADD_NEWLINE" == true ]] && (( ! $+_p9k__empty_line_i )) && (( above++ ))
    for (( i = 1; i < $#lines; i++ )); do
        _term_marks_rows "$lines[i]" $col
        (( above += REPLY, col = 0 ))
    done
    _term_marks_rows "$lines[-1]" $col
    (( up = above + REPLY - 1 ))
    (( above > 0 && up < LINES )) || return 0

    zle -R   # with type-ahead, the line may not have been drawn yet
    # Save cursor, go to the prompt's first row, delete rows, restore cursor so
    # zle's idea of where it is still holds. Each row is blanked first because
    # Terminal moves a line deleted at the very top of the screen to scrollback.
    print -rn -- $'\e7\e['"${up}A${(pl:$(( above * 7 ))::\e[2K\e[M:)}"$'\e8'
}

# Remember the command as typed. $history can't be used: it omits commands that
# start with a space.
_term_marks_preexec() { _term_marks_last="${1:-$3}" }
autoload -Uz add-zsh-hook
add-zsh-hook preexec _term_marks_preexec

# Terminal's scrollback for this tab, as text.
_term_marks_history() {
    /usr/bin/osascript - "$TTY" <<'EOS'
on run argv
    tell application "Terminal"
        repeat with w in windows
            repeat with t in tabs of w
                if tty of t is (item 1 of argv) then return history of t
            end repeat
        end repeat
    end tell
    error "tab not found"
end run
EOS
}

# Sets reply to the last command and its output, given the scrollback lines.
# Reads the text rather than the marks, so it works even where a mark was lost.
_term_marks_extract() {
    emulate -L zsh -o extended_glob
    local cmd="${${${_term_marks_last%%[[:cntrl:]]*}##[[:space:]]#}%%[[:space:]]#}"
    reply=()
    [[ -n "$cmd" ]] || return 1
    # A prefix is enough to match on, and can't be split by line wrapping.
    cmd="${cmd[1,$(( COLUMNS / 2 - 4 < 60 ? COLUMNS / 2 - 4 : 60 ))]}"

    local -i live=${argv[(I)❯*]} first last    # the prompt we're sitting at
    (( live > 1 )) || return 1
    local -a above=("${(@)argv[1,live-1]}")
    first=${above[(I)❯[[:space:]]#${(b)cmd}*]}
    (( first )) || return 1

    local REPLY
    _term_marks_prompt_rows
    last=$(( live - 1 - REPLY ))
    # Drop blank lines and prompts where Return was pressed on an empty line.
    while (( last > first )) && [[ "$argv[last]" == (❯|)[[:space:]]# ]]; do (( last-- )); done
    reply=("${argv[first]##❯[[:space:]]#}" "${(@)argv[first+1,last]}")
}

copy-last-command() {
    local text
    local -a reply
    if ! text="$(_term_marks_history 2>/dev/null)"; then
        zle -M "Couldn't read this tab's scrollback from Terminal"
        return 1
    fi
    if ! _term_marks_extract "${(@f)text}"; then
        zle -M "Last command is no longer in the scrollback; clipboard unchanged"
        return 1
    fi
    print -rn -- "${(F)reply}" | pbcopy && zle -M "Copied last command and output (${#reply} lines)"
}
zle -N copy-last-command
bindkey '^X^Y' copy-last-command
