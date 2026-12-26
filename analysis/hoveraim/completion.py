"""Tab-completion scripts for bash, zsh, fish and PowerShell, built from the argparse tree (`hoveraim completion`).

The scripts are plain text with every command and option written in, so a Tab never starts hoveraim (the one-file
build takes a second or two to start). Old command names (cli.ALIASES) are left out.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

THREADS = ("full", "half", "quarter")


@dataclass
class _Opt:
    flags: list[str]
    help: str
    takes_value: bool
    choices: list[str] = field(default_factory=list)
    path: bool = False


@dataclass
class _Cmd:
    name: str
    help: str
    opts: list[_Opt]
    words: list[str]  # choices of its positional argument
    path_arg: bool  # its positional argument is a path


def _first_sentence(text: str) -> str:
    text = (text or "").replace("%(default)s", "").replace("%%", "%").strip()
    return text.split(". ")[0].split(" (")[0].rstrip(".")


def _model(parser: argparse.ArgumentParser) -> tuple[list[_Opt], list[_Cmd]]:
    from .cli import COMMANDS
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    top = [_Opt(list(a.option_strings), _first_sentence(a.help), False) for a in parser._actions
           if a.option_strings]
    cmds = []
    for _, name, text in COMMANDS:
        p = sub.choices[name]
        opts, words, path_arg = [], [], False
        for a in p._actions:
            if a.option_strings:
                takes = a.nargs != 0
                choices = [str(c) for c in a.choices] if a.choices else (list(THREADS) if a.dest == "threads" else [])
                opts.append(_Opt(list(a.option_strings), _first_sentence(a.help), takes, choices,
                                 takes and a.type is Path))
            else:
                words += [str(c) for c in a.choices or []]
                path_arg = path_arg or a.type is Path
        cmds.append(_Cmd(name, _first_sentence(text), opts, words, path_arg))
    return top, cmds


def _flags(opts: list[_Opt]) -> list[str]:
    return [f for o in opts for f in o.flags]


# ---------- bash ----------

def _bash(top: list[_Opt], cmds: list[_Cmd]) -> str:
    cases = []
    for c in cmds:
        value_cases = []
        for o in c.opts:
            if not o.takes_value:
                continue
            pat = "|".join(o.flags)
            if o.choices:
                value_cases.append(f'                {pat}) COMPREPLY=($(compgen -W "{" ".join(o.choices)}" -- "$cur")); return;;')
            else:
                value_cases.append(f'                {pat}) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -f -- "$cur")); return;;')
        words = " ".join(_flags(c.opts) + c.words)
        body = []
        if value_cases:
            body.append('            case "$prev" in\n' + "\n".join(value_cases) + "\n            esac")
        if c.path_arg:
            body.append('            if [[ "$cur" != -* ]]; then compopt -o filenames 2>/dev/null; '
                        'COMPREPLY=($(compgen -d -- "$cur")); return; fi')
        body.append(f'            COMPREPLY=($(compgen -W "{words}" -- "$cur"))')
        cases.append(f"        {c.name})\n" + "\n".join(body) + "\n            ;;")
    names = " ".join([c.name for c in cmds] + _flags(top))
    return f"""# hoveraim tab completion for bash. Load it with: eval "$(hoveraim completion bash)"
_hoveraim() {{
    local cur prev cmd i
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev=""
    (( COMP_CWORD > 0 )) && prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    cmd=""
    for (( i = 1; i < COMP_CWORD; i++ )); do
        case "${{COMP_WORDS[i]}}" in
            -*) ;;
            *) cmd="${{COMP_WORDS[i]}}"; break ;;
        esac
    done
    if [[ -z "$cmd" ]]; then
        COMPREPLY=($(compgen -W "{names}" -- "$cur"))
        return
    fi
    case "$cmd" in
{chr(10).join(cases)}
    esac
}}
complete -F _hoveraim hoveraim
"""


# ---------- zsh ----------

def _zq(s: str) -> str:
    """Text inside a single-quoted _arguments/_describe spec."""
    return s.replace("'", "'\\''").replace("[", "(").replace("]", ")").replace(":", " -")


def _zsh(top: list[_Opt], cmds: list[_Cmd]) -> str:
    described = "\n".join(f"        '{c.name}:{_zq(c.help)}'" for c in cmds)
    cases = []
    for c in cmds:
        specs = []
        for o in c.opts:
            if len(o.flags) > 1:
                excl = "(" + " ".join(o.flags) + ")"
                names = "{" + ",".join(o.flags) + "}"
                head = f"'{excl}'{names}'[{_zq(o.help)}]"
            else:
                rep = "*" if o.flags[0] == "--preset" else ""
                head = f"'{rep}{o.flags[0]}[{_zq(o.help)}]"
            if o.takes_value:
                action = f"({' '.join(o.choices)})" if o.choices else "_files"
                head += f":value:{action}"
            specs.append(head + "'")
        if c.words:
            specs.append(f"'1:value:({' '.join(c.words)})'")
        elif c.path_arg:
            specs.append("'1:folder:_files -/'")
        args = " \\\n                ".join(specs)
        cases.append(f"        {c.name})\n            _arguments \\\n                {args}\n            ;;")
    return f"""#compdef hoveraim
# hoveraim tab completion for zsh. Load it from ~/.zshrc with: eval "$(hoveraim completion zsh)"
_hoveraim() {{
    local -a commands
    commands=(
{described}
    )
    if (( CURRENT == 2 )); then
        _describe -t commands 'hoveraim command' commands
        return
    fi
    shift words
    (( CURRENT-- ))
    case "${{words[1]}}" in
{chr(10).join(cases)}
    esac
}}
if ! (( $+functions[compdef] )); then
    autoload -Uz compinit && compinit
fi
compdef _hoveraim hoveraim
"""


# ---------- fish ----------

def _fq(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _fish(top: list[_Opt], cmds: list[_Cmd]) -> str:
    names = " ".join(c.name for c in cmds)
    lines = ["# hoveraim tab completion for fish. Save it as ~/.config/fish/completions/hoveraim.fish",
             "complete -c hoveraim -f"]
    for c in cmds:
        lines.append(f"complete -c hoveraim -n 'not __fish_seen_subcommand_from {names}' -a {c.name} -d {_fq(c.help)}")
    for o in top:
        lines.append(f"complete -c hoveraim -n 'not __fish_seen_subcommand_from {names}' {_fish_flags(o)} "
                     f"-d {_fq(o.help)}")
    for c in cmds:
        cond = f"-n '__fish_seen_subcommand_from {c.name}'"
        for o in c.opts:
            extra = ""
            if o.takes_value:
                extra = f" -x -a {_fq(' '.join(o.choices))}" if o.choices else " -r -F"
            lines.append(f"complete -c hoveraim {cond} {_fish_flags(o)}{extra} -d {_fq(o.help)}")
        if c.words:
            lines.append(f"complete -c hoveraim {cond} -a {_fq(' '.join(c.words))}")
        elif c.path_arg:
            lines.append(f"complete -c hoveraim {cond} -a '(__fish_complete_directories)'")
    return "\n".join(lines) + "\n"


def _fish_flags(o: _Opt) -> str:
    out = []
    for f in o.flags:
        out.append(f"-l {f[2:]}" if f.startswith("--") else f"-s {f[1:]}")
    return " ".join(out)


# ---------- PowerShell ----------

def _pq(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _plist(items: list[str]) -> str:
    return "@(" + ", ".join(_pq(i) for i in items) + ")"


def _powershell(top: list[_Opt], cmds: list[_Cmd]) -> str:
    opts = "\n".join(f"        {_pq(c.name)} = {_plist(_flags(c.opts) + c.words)}" for c in cmds)
    values, paths = [], []
    for c in cmds:
        for o in c.opts:
            if not o.takes_value:
                continue
            for f in o.flags:
                if o.choices:
                    values.append(f"        {_pq(c.name + ' ' + f)} = {_plist(o.choices)}")
                else:
                    paths.append(c.name + " " + f)
    names = _plist([c.name for c in cmds] + _flags(top))
    return f"""# hoveraim tab completion for PowerShell. Add to your profile ($PROFILE):
#   hoveraim completion powershell | Out-String | Invoke-Expression
Register-ArgumentCompleter -Native -CommandName hoveraim, hoveraim.exe -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $names = {names}
    $options = @{{
{opts}
    }}
    $values = @{{
{chr(10).join(values)}
    }}
    $paths = {_plist(paths)}
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 | ForEach-Object {{ $_.Extent.Text }})
    if ($wordToComplete -ne '' -and $words.Count -gt 0) {{ $words = @($words | Select-Object -SkipLast 1) }}
    $cmd = $words | Where-Object {{ -not $_.StartsWith('-') }} | Select-Object -First 1
    $prev = if ($words.Count -gt 0) {{ $words[-1] }} else {{ '' }}
    if (-not $cmd) {{ $candidates = $names }}
    elseif ($values.ContainsKey("$cmd $prev")) {{ $candidates = $values["$cmd $prev"] }}
    elseif ($paths -contains "$cmd $prev") {{ return }}
    elseif ($options.ContainsKey($cmd)) {{ $candidates = $options[$cmd] }}
    else {{ return }}
    $candidates | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }}
}}
"""


def script(shell: str, parser: argparse.ArgumentParser) -> str:
    """The completion script for shell: bash, zsh, fish or powershell."""
    makers = {"bash": _bash, "zsh": _zsh, "fish": _fish, "powershell": _powershell}
    if shell not in makers:
        raise ValueError(f"no completion for {shell!r} (choose from {', '.join(makers)})")
    return makers[shell](*_model(parser))
