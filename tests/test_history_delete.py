import base64
import os
from pathlib import Path
import pty
import re
import select
import shlex
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class HistoryDeletionTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.history = Path(self.temporary_directory.name) / "history"
        self.environment = dict(
            os.environ, ZFH_HISTORY_FILE=str(self.history), TERM="xterm-256color"
        )

    def list_history(self):
        return subprocess.check_output(
            [ROOT / "bin/fzf-hist-list"], env=self.environment
        )

    def delete_in_picker(self, entry):
        master, slave = pty.openpty()
        delete_command = shlex.quote(str(ROOT / "bin/fzf-hist-delete"))
        binding = f"start:execute-silent({delete_command} {{3}} {{1}} {{4}})+abort"
        process = subprocess.Popen(
            [
                "fzf", "--ansi", "--delimiter=\t", "--with-nth=2",
                "--nth=1", "--sync", "--bind", binding,
            ],
            stdin=subprocess.PIPE, stdout=slave, stderr=slave, env=self.environment,
        )
        os.close(slave)
        try:
            process.stdin.write(entry + b"\n")
            process.stdin.close()
            while process.poll() is None:
                if not select.select([master], [], [], 5)[0]:
                    self.fail("fzf did not finish deleting the entry")
                try:
                    os.read(master, 65536)
                except OSError:
                    break
            process.wait(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            os.close(master)

    def test_deleted_commands_stay_deleted_when_reopening(self):
        commands = [
            b"git branch",
            b"echo 'quoted' \\ path",
            "echo 中文".encode(),
            b"echo broken \x80\xaf",
            b"echo \x1b[31mcolored\x1b[0m",
            b"git checkout \tlegacy-tab",
            b"for i in 1 2\x1edo echo $i\x1edone",
        ]
        survivor = b"/other/repo\techo keep\n"
        for command in commands:
            with self.subTest(command=command):
                self.history.write_bytes(
                    survivor + b"/test/repo\t" + command + b"\n"
                )
                entry = self.list_history().splitlines()[0]
                self.delete_in_picker(entry)
                self.assertEqual(self.history.read_bytes(), survivor)
                self.assertNotIn(command.hex().encode(), self.list_history())

    def test_missing_entry_reports_failure_and_preserves_history(self):
        original = b"/test/repo\techo keep\n"
        self.history.write_bytes(original)
        result = subprocess.run(
            [ROOT / "bin/fzf-hist-delete", "/test/repo", "missing"],
            env=self.environment,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.history.read_bytes(), original)

    def test_cd_insert_changes_directory_and_refreshes_prompt(self):
        directory = self.temporary_directory.name
        self.history.write_text(f"{directory}\techo selected\n")
        entry = self.list_history().decode().rstrip("\n")
        environment = dict(self.environment, PICKER_ENTRY=entry)
        result = subprocess.check_output(
            [
                "zsh", "-f", "-c", '''
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                fzf() { cat >/dev/null; printf '%s\n' ctrl-j "$PICKER_ENTRY"; }
                zle() { :; }
                refresh_prompt() { print -r -- "precmd in $PWD" }
                precmd_functions=(refresh_prompt)
                fzf-dir-history-widget
                printf '%s\n' "$PWD" "$BUFFER"
                ''', "test", str(ROOT),
            ],
            env=environment,
        )
        self.assertEqual(
            result.decode().splitlines(),
            [f"precmd in {directory}", directory, "echo selected"],
        )

    def test_listing_keeps_latest_per_command_or_per_directory(self):
        self.history.write_bytes(
            b"/repo/a\tnpm run dev\n"
            b"/repo/b\tnpm run dev\n"
            b"/repo/a\tnpm run dev\n"
            b"/repo/b\tgit status\n"
        )

        def listed(*directory):
            output = subprocess.check_output(
                [ROOT / "bin/fzf-hist-list", *directory], env=self.environment
            )
            return [
                re.sub(rb"\x1b\[[0-9;]*m", b"", line).split(b"\t")[:3]
                for line in output.splitlines()
            ]

        self.assertEqual(listed(), [
            [b"git status", b"git status  repo/b", b"/repo/b"],
            [b"npm run dev", b"npm run dev  repo/a", b"/repo/a"],
        ])
        self.assertEqual(listed("/repo/b"), [
            [b"git status", b"git status", b"/repo/b"],
            [b"npm run dev", b"npm run dev", b"/repo/b"],
        ])

    def test_deleting_in_all_view_removes_command_from_every_directory(self):
        self.history.write_bytes(
            b"/repo/a\tnpm run dev\n/repo/b\tnpm run dev\n/repo/b\tgit status\n"
        )
        subprocess.run(
            [ROOT / "bin/fzf-hist-delete", "/repo/b", "npm run dev"],
            env=dict(self.environment, ZFH_DELETE_ALL_DIRECTORIES="1"),
            check=True,
        )
        self.assertEqual(self.history.read_bytes(), b"/repo/b\tgit status\n")

    def test_startup_compacts_history_once_it_has_doubled(self):
        compacted_size_file = Path(f"{self.history}.compacted-size")
        initial = b"/repo/a\tmake test\n"
        self.history.write_bytes(initial)

        def start_shell(*commands):
            script = 'source "$1/zsh-fzf-dir-history.plugin.zsh"; shift'
            script += '; for command; do _zfh_record_command "$command"; done'
            result = subprocess.run(
                ["zsh", "-f", "-c", script, "test", str(ROOT), *commands],
                cwd="/", env=self.environment, check=True, capture_output=True,
            )
            self.assertEqual((result.stdout, result.stderr), (b"", b""))

        start_shell("make test", "git status", "make test")
        self.assertEqual(compacted_size_file.read_text(), f"{len(initial)}\n")
        self.assertEqual(
            self.history.read_bytes(),
            initial + b"/\tmake test\n/\tgit status\n/\tmake test\n",
        )

        start_shell()
        expected = initial + b"/\tgit status\n/\tmake test\n"
        for _ in range(50):
            if self.history.read_bytes() == expected:
                break
            time.sleep(0.1)
        self.assertEqual(self.history.read_bytes(), expected)
        self.assertEqual(compacted_size_file.read_text(), f"{len(expected)}\n")
    def test_recording_hook_coexists_with_existing_zshaddhistory(self):
        hooks = subprocess.check_output(
            [
                "zsh", "-f", "-c", '''
                zshaddhistory() { print -r -- "$1" >> "$2.user" }
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                print -r -- "${functions[zshaddhistory]}" $zshaddhistory_functions
                ''', "test", str(ROOT),
            ],
            env=self.environment,
        )
        self.assertEqual(hooks.decode().split()[-1:], ["_zfh_record_command"])
        self.assertIn("$2.user", hooks.decode())

    def test_bind_key_opens_picker_in_emacs_and_vi_keymaps(self):
        environment = {
            key: value for key, value in self.environment.items()
            if key not in ("EDITOR", "VISUAL")
        }
        bindings = subprocess.check_output(
            [
                "zsh", "-f", "-c", '''
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                for keymap in emacs viins vicmd; do bindkey -M $keymap "^R"; done
                ''', "test", str(ROOT),
            ],
            env=environment,
        )
        self.assertEqual(
            bindings.decode().splitlines(), ['"^R" fzf-dir-history-widget'] * 3
        )

    def test_selection_replaces_command_line_searched_from_typed_text(self):
        self.history.write_text("/\tgit status\n")
        entry = self.list_history().decode().rstrip("\n")
        result = subprocess.check_output(
            [
                "zsh", "-f", "-c", '''
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                fzf() {
                  cat >/dev/null
                  print -r -- "${@[${@[(i)--query]} + 1]}" > "$QUERY_FILE"
                  printf '%s\n' enter "$PICKER_ENTRY"
                }
                zle() { :; }
                LBUFFER="git " RBUFFER='commit -m "fix"' BUFFER='git commit -m "fix"'
                fzf-dir-history-widget
                printf '%s\n' "$BUFFER" "$CURSOR" "$(<$QUERY_FILE)"
                ''', "test", str(ROOT),
            ],
            cwd="/",
            env=dict(self.environment, PICKER_ENTRY=entry, QUERY_FILE=f"{self.history}.query"),
        )
        self.assertEqual(result.decode().splitlines(), ["git status", "10", "git "])

    def test_picker_opens_all_history_when_directory_has_none(self):
        self.history.write_text("/elsewhere\techo other\n/\techo here\n")
        for directory, prompt, header_start, first_entry in (
            ("/", "Current dir> ", "^s all", "echo here"),
            (self.temporary_directory.name, "All> ", "No history in this directory", "echo here"),
        ):
            with self.subTest(directory=directory):
                result = subprocess.check_output(
                    [
                        "zsh", "-f", "-c", '''
                        source "$1/zsh-fzf-dir-history.plugin.zsh"
                        fzf() {
                          local first_entry
                          IFS= read -r first_entry
                          cat >/dev/null
                          printf '%s\n' "${@[${@[(i)--prompt]} + 1]}" \
                            "${@[${@[(i)--header]} + 1]}" "${first_entry%%$'\t'*}" >&2
                        }
                        zle() { :; }
                        fzf-dir-history-widget
                        ''', "test", str(ROOT),
                    ],
                    cwd=directory, env=self.environment, stderr=subprocess.STDOUT,
                )
                prompt_line, header, entry = result.decode().splitlines()
                self.assertEqual(prompt_line, prompt)
                self.assertTrue(header.startswith(header_start), header)
                self.assertEqual(entry, first_entry)

    def test_copy_sends_original_command_to_terminal_clipboard(self):
        command = "for i in 1 2\x1edo printf '%s\\n' \"$i\"\x1fdone"
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.execv(str(ROOT / "bin/fzf-hist-copy"), ["fzf-hist-copy", command])
            finally:
                os._exit(127)
        output = b""
        while True:
            try:
                chunk = os.read(terminal, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        os.waitpid(pid, 0)
        os.close(terminal)
        original = "for i in 1 2\ndo printf '%s\\n' \"$i\"\tdone"
        self.assertEqual(
            output,
            b"\x1b]52;c;" + base64.b64encode(original.encode()) + b"\x07",
        )

    def test_accepting_empty_list_keeps_prompt_and_directory(self):
        self.history.write_text("/elsewhere\techo other\n")
        for key in ("enter", "ctrl-j"):
            with self.subTest(key=key):
                result = subprocess.run(
                    [
                        "zsh", "-f", "-c", '''
                        source "$1/zsh-fzf-dir-history.plugin.zsh"
                        fzf() { cat >/dev/null; printf '%s\n' "$PICKER_KEY"; return 1; }
                        zle() { :; }
                        LBUFFER="draft"
                        fzf-dir-history-widget
                        printf '%s\n' "$PWD" "$LBUFFER"
                        ''', "test", str(ROOT),
                    ],
                    cwd="/", env=dict(self.environment, PICKER_KEY=key),
                    capture_output=True,
                )
                self.assertEqual(result.stdout.decode().splitlines(), ["/", "draft"])

    def test_multiline_and_tab_commands_are_restored_on_insert(self):
        commands = {
            "multi-line": "for i in 1 2\ndo\n  echo $i\ndone",
            "tab": "printf 'a\tb'",
        }
        for name, command in commands.items():
            with self.subTest(name):
                self.history.unlink(missing_ok=True)
                subprocess.run(
                    ["zsh", "-f", "-c",
                     'source "$1/zsh-fzf-dir-history.plugin.zsh"; _zfh_record_command "$2"',
                     "test", str(ROOT), command + "\n"],
                    cwd="/", env=self.environment, check=True,
                )
                self.assertEqual(len(self.history.read_bytes().splitlines()), 1)
                self.assertEqual(self.inserted_command(), command)

        self.history.write_bytes(b"/\tgit checkout \tlegacy-tab\n")
        self.assertEqual(self.inserted_command(), "git checkout \tlegacy-tab")

    def inserted_command(self):
        entry = self.list_history().decode().rstrip("\n")
        result = subprocess.check_output(
            [
                "zsh", "-f", "-c", '''
                source "$1/zsh-fzf-dir-history.plugin.zsh"
                fzf() { cat >/dev/null; printf '%s\n' enter "$PICKER_ENTRY"; }
                zle() { :; }
                fzf-dir-history-widget
                print -rn -- "$BUFFER"
                ''', "test", str(ROOT),
            ],
            env=dict(self.environment, PICKER_ENTRY=entry),
        )
        return result.decode()


if __name__ == "__main__":
    unittest.main()
