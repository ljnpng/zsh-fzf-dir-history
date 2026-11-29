# =============================================================================
# zsh-fzf-dir-history: directory-aware command history with fzf
# =============================================================================

0=${(%):-%N}
_ZFH_DIR="${0:A:h}"

# --- Dependencies -----------------------------------------------------------
# Source fzf key bindings and completion (platform-aware)
if [[ "$OSTYPE" == darwin* ]]; then
  [ -f ~/.fzf.zsh ] && source ~/.fzf.zsh
elif (( $+commands[fzf] )); then
  source <(fzf --zsh)
fi

# Add plugin bin/ to PATH (idempotent)
[[ ":$PATH:" != *":${_ZFH_DIR}/bin:"* ]] && export PATH="${_ZFH_DIR}/bin:$PATH"

# --- Configuration (override via env vars before sourcing) -------------------
: ${ZFH_HISTORY_FILE:="$HOME/.zsh_dir_history"}
: ${ZFH_BIND_KEY:="^R"}
: ${ZFH_TOGGLE_SCOPE_KEY:="ctrl-s"}
: ${ZFH_CD_INSERT_KEY:="ctrl-j"}
: ${ZFH_INSERT_KEY:="enter"}
: ${ZFH_COPY_KEY:="ctrl-y"}
: ${ZFH_DELETE_KEY:="ctrl-d"}

# --- FZF default options (only set if user hasn't customized) ----------------
if [[ -z "$FZF_DEFAULT_OPTS" ]]; then
  export FZF_DEFAULT_OPTS="
    --height 40%
    --layout=reverse
    --border
    --inline-info
    --exact
  "
fi

# --- History hook ------------------------------------------------------------
_cmd_dir_history="$ZFH_HISTORY_FILE"

_zfh_record_command() {
  # Newlines and tabs are stored as \x1e and \x1f to keep one record per line.
  local cmd="${1%%$'\n'}"
  cmd=${cmd//$'\n'/$'\x1e'}
  cmd=${cmd//$'\t'/$'\x1f'}
  [[ -z "$cmd" || "$cmd" == " "* ]] && return 0
  printf '%s\t%s\n' "$PWD" "$cmd" >> "$_cmd_dir_history"
  return 0
}
autoload -Uz add-zsh-hook
add-zsh-hook zshaddhistory _zfh_record_command

# --- Compaction --------------------------------------------------------------
# History is append-only; compact in the background once the file has doubled
# since the last compaction, so the amortized cost per command stays constant.
_zfh_compact_history_if_grown() {
  local compacted_size_file="$_cmd_dir_history.compacted-size"
  local -a history_size
  local compacted_size

  [[ -f "$_cmd_dir_history" ]] || return 0
  zmodload -F zsh/stat b:zstat 2>/dev/null || return 0
  zstat -A history_size +size -- "$_cmd_dir_history" 2>/dev/null || return 0

  [[ -r "$compacted_size_file" ]] && read -r compacted_size < "$compacted_size_file"
  if [[ "$compacted_size" != <-> ]]; then
    print -r -- "${history_size[1]}" > "$compacted_size_file"
    return 0
  fi

  (( history_size[1] > 2 * compacted_size )) || return 0
  ZFH_HISTORY_FILE="$_cmd_dir_history" "$_ZFH_DIR/bin/fzf-hist-compact" &>/dev/null &!
}
_zfh_compact_history_if_grown

# --- Ctrl+R widget -----------------------------------------------------------
fzf-dir-history-widget() {
  local selected selected_key selected_entry selected_command selected_directory
  local history_header="$ZFH_TOGGLE_SCOPE_KEY current/all · $ZFH_CD_INSERT_KEY cd+insert · $ZFH_COPY_KEY copy · $ZFH_DELETE_KEY delete"
  history_header="${history_header//ctrl-/^}"
  local delete_key_label="${ZFH_DELETE_KEY//ctrl-/^}"
  local delete_command="ZFH_HISTORY_FILE=${(q)_cmd_dir_history} ${(q)_ZFH_DIR}/bin/fzf-hist-delete"
  local list_command="ZFH_HISTORY_FILE=${(q)_cmd_dir_history} ${(q)_ZFH_DIR}/bin/fzf-hist-list"
  local -x _ZFH_ALL_HISTORY_COMMAND="$list_command"
  local -x _ZFH_CURRENT_HISTORY_COMMAND="$list_command ${(q)PWD}"
  selected=$(ZFH_HISTORY_FILE="$_cmd_dir_history" "$_ZFH_DIR/bin/fzf-hist-list" "$PWD" | \
    fzf --ansi --delimiter='\t' \
        --with-nth=2 \
        --nth=1 \
        --no-preview \
        --scheme=history \
        --exact \
        --prompt 'Current dir> ' \
        --query "$LBUFFER" \
        --expect="$ZFH_INSERT_KEY,$ZFH_CD_INSERT_KEY" \
        --header "$history_header" \
        --bind "${ZFH_TOGGLE_SCOPE_KEY}:transform:
          if [ \"\$FZF_PROMPT\" = 'Current dir> ' ]; then
            printf '%s\n' \"change-prompt(All> )+reload(\$_ZFH_ALL_HISTORY_COMMAND)\"
          else
            printf '%s\n' \"change-prompt(Current dir> )+reload(\$_ZFH_CURRENT_HISTORY_COMMAND)\"
          fi
        " \
        --bind "${ZFH_COPY_KEY}:execute-silent(printf '%s' {1} | tr '\036\037' '\n\t' | pbcopy)+abort" \
        --bind "${ZFH_DELETE_KEY}:wait+transform(
          [ \"\$FZF_MATCH_COUNT\" -gt 0 ] || exit 0
          [ \"\$FZF_PROMPT\" = 'All> ' ] && export ZFH_DELETE_ALL_DIRECTORIES=1
          if $delete_command {3} {1} {4}; then
            printf '%s\n' 'exclude+change-header($history_header)'
          else
            printf '%s\n' 'change-header(Delete failed · $delete_key_label retry)'
          fi
        )")
  # --expect prints the pressed key even when no entry is selected.
  if [[ "$selected" != *$'\n'* ]]; then
    zle reset-prompt
    return
  fi

  selected_key=${selected%%$'\n'*}
  selected_entry=${selected#*$'\n'}
  selected_command=${selected_entry%%$'\t'*}
  selected_command=${selected_command//$'\x1e'/$'\n'}
  selected_command=${selected_command//$'\x1f'/$'\t'}
  selected_entry=${selected_entry%$'\t'*}
  selected_directory=${selected_entry##*$'\t'}

  if [[ "$selected_key" == "$ZFH_CD_INSERT_KEY" ]] && ! builtin cd -- "$selected_directory"; then
    zle -M "Cannot change directory: $selected_directory"
    zle reset-prompt
    return 1
  fi

  BUFFER="$selected_command"
  CURSOR=$#BUFFER
  zle reset-prompt
}
zle -N fzf-dir-history-widget
bindkey -M emacs "$ZFH_BIND_KEY" fzf-dir-history-widget
bindkey -M viins "$ZFH_BIND_KEY" fzf-dir-history-widget
bindkey -M vicmd "$ZFH_BIND_KEY" fzf-dir-history-widget
