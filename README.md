# zsh-fzf-dir-history

Directory-aware command history for Zsh, powered by [fzf](https://github.com/junegunn/fzf).

Standard Zsh history is global — you get the same results no matter where you are. This plugin records **which directory** each command was run in, and shows that context when you search with `Ctrl+R`.

![demo](demo.gif)

## Features

- Every command is saved with its working directory
- `Ctrl+R` opens fzf with directory context shown alongside each command
- Automatic deduplication — only the most recent occurrence is shown
- `Ctrl+D` to delete an entry inline, `Ctrl+Y` to copy
- `Ctrl+S` to switch between the current directory and all history
- `Ctrl+J` to change to the recorded directory and insert the command

## Requirements

- Zsh
- [fzf](https://github.com/junegunn/fzf) (v0.74+)
- awk (system default is fine)

Copying (`Ctrl+Y`) uses the OSC 52 terminal escape sequence, so it works locally and over SSH in terminals that support it. Inside tmux, enable `set -g set-clipboard on`.

## Install

### zinit

```zsh
zinit light ljnpng/zsh-fzf-dir-history
```

### oh-my-zsh

```zsh
git clone https://github.com/ljnpng/zsh-fzf-dir-history \
  ${ZSH_CUSTOM:-~/.oh-my-zsh/custom}/plugins/zsh-fzf-dir-history
```

Add to `.zshrc`:

```zsh
plugins=(... zsh-fzf-dir-history)
```

### Manual

```zsh
git clone https://github.com/ljnpng/zsh-fzf-dir-history ~/.zsh-fzf-dir-history
echo 'source ~/.zsh-fzf-dir-history/zsh-fzf-dir-history.plugin.zsh' >> ~/.zshrc
```

## Configuration

Set these environment variables **before** sourcing the plugin:

| Variable | Default | Description |
|---|---|---|
| `ZFH_HISTORY_FILE` | `~/.zsh_dir_history` | Path to the history file |
| `ZFH_BIND_KEY` | `^R` | Key binding for the history widget in the emacs, viins, and vicmd keymaps |
| `ZFH_TOGGLE_SCOPE_KEY` | `ctrl-s` | Toggle current directory / all history |
| `ZFH_CD_INSERT_KEY` | `ctrl-j` | Change directory and insert the command |
| `ZFH_INSERT_KEY` | `enter` | Insert the command |
| `ZFH_COPY_KEY` | `ctrl-y` | Copy the command |
| `ZFH_DELETE_KEY` | `ctrl-d` | Delete the entry |

`ZFH_BIND_KEY` uses Zsh `bindkey` notation. Picker bindings use fzf key names, such as `ctrl-s`, `alt-j`, or `f2`. Assign a distinct key to each action. The picker header omits plain insertion and abbreviates `ctrl-` as `^`.

Example:

```zsh
export ZFH_HISTORY_FILE="$HOME/.my_dir_history"
export ZFH_BIND_KEY="^R"
export ZFH_TOGGLE_SCOPE_KEY="alt-s"
export ZFH_CD_INSERT_KEY="alt-j"
```

## Keybindings (inside fzf)

| Key | Action |
|---|---|
| `Ctrl+Y` | Copy selected command to clipboard |
| `Ctrl+D` | Delete selected entry from history |
| `Ctrl+S` | Toggle current directory / all history, preserving the search query |
| `Enter` | Insert command into prompt |
| `Ctrl+J` | Change to the recorded directory, then insert the command |

The picker starts with the current directory's history, or with all history when the current directory has none; press `Ctrl+S` to switch. Current directory filtering uses the exact directory where the picker was opened, excluding subdirectories. Directory labels appear only in the all history view, where they are also searchable.

Text typed before opening the picker becomes the initial search query. The selected command replaces the whole command line and is not executed. If changing directory fails, the prompt content is preserved.

`Ctrl+D` removes an entry from the list after the history file is updated. In the current directory view it deletes the command from this directory; in the all history view it deletes the command from every directory. If the update fails, the entry remains and the header shows an error.
Deletion uses an encoded source record so commands containing invalid UTF-8 bytes or ANSI escapes can still be removed.

## How it works

1. `zshaddhistory` hook appends every command with `$PWD` to a TSV file
2. On `Ctrl+R`, `fzf-hist-list` reads the file in reverse, deduplicates, and formats entries
3. fzf displays commands, with abbreviated directory paths in gray in the all history view
4. Selected command is inserted into the current prompt

Each command is retained once per directory. The current directory view shows the latest run of each command in that directory; the all history view shows each command once, with the directory of its latest run.

Newlines and tabs in a command are stored as `\x1e` and `\x1f`, so each record stays on one line. The picker shows them as `↵` and `⇥`, and inserting or copying restores the original command.

The history file is append-only. When a shell starts and the file has grown to more than twice its size after the last compaction, `fzf-hist-compact` runs in the background and keeps only the latest record of each directory and command. The size after compaction is stored in `$ZFH_HISTORY_FILE.compacted-size`.

## License

MIT
