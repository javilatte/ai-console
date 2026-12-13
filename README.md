<p align="center">
  <img src="_web/static/icon.svg" width="96" height="96" alt="AI Console">
</p>

<h1 align="center">AI Console</h1>

<p align="center">
  Work with your AI from any device, and teach it how you work.<br>
  <sub>A self-hosted web console for AI coding agents (Claude Code or a local model), plus a plain-markdown folder of flows, agents and skills that tells them how you work.</sub>
</p>

<p align="center">
  <sub>Based on <a href="https://github.com/RinDig/icm-architect">RinDig/icm-architect</a>, which turns a folder structure into an agent's architecture.</sub>
</p>

---

## What it is

Two things that work together:

1. **A web console.** You open sessions of your AI (Claude Code or a local model) in the browser, on your phone too, and they keep running when you close the tab.
2. **A folder that teaches the AI to work like you.** Flows (how a code task is done, with a stop for your approval and one to check you understood), agents (planner, implementer, verifier…), skills, assistants and a map of what you are learning. They are `markdown` files, so any AI that reads files can use them.

Nothing to install: the server is standard-library Python and the interface is plain JavaScript with no build step.

> The interface and the bundled flows, agents and docs are written in Spanish. The code, comments, tests and commit messages are in English.

## What you can do

- **Persistent consoles.** Each one is a `tmux` session; pick it up from another browser or device. On a phone there is a key row (Esc, Tab, Ctrl, arrows) and a "waiting for you" flag when the AI asks you something.
- **Isolated by default.** Each console runs inside `bwrap` and only sees its project, your work folder read-only, and its own account. It cannot see your `~/.ssh`, other projects or the portal's secrets.
- **Several accounts and engines.** Claude Code, or a local model behind an OpenAI-compatible API (LM Studio, Ollama…). Each window can show a 3-letter tag and a colour so you can tell accounts apart.
- **Projects from the web.** A wizard to start from scratch, use an existing folder or clone a URL, and open a console inside it.
- **Scheduled tasks** that start an unattended console and leave the files for you to review.
- **Push notifications** when a console finishes or needs an answer.
- **A folder editor**, with Git sync and proposals the AI leaves for you to apply.
- **Knowledge.** A map of concepts with its debt ("the AI did this and you don't understand it yet") and reviews, so going faster does not mean losing control.
- **Sign-in:** username, password and TOTP code, or a passkey. Light, dark or automatic theme.

## How it fits together

```
   your phone / browser                        your machine (with tmux, bwrap and your AI)
   ────────────────────                        ───────────────────────────────────────────
          HTTPS                                  ┌───────────────────────────┐
   ┌──────────────┐   signed link (HMAC)         │  runner                   │
   │    portal    │ ◄──────────────────────────  │  consoles · accounts ·    │
   │ login + page │   opened by the runner       │  sandbox · your files     │
   └──────────────┘                              └───────────────────────────┘
```

- **One machine:** `--role both` (the default), and you sign in through `localhost`.
- **Portal and runner apart:** the portal (login and page) can live on an exposed server; the runner, at home, **connects out to it** and opens no port. The portal can only ask for a closed list of operations, never "run this".

## Getting started (one machine)

You need Python 3.11+, `tmux`, `bubblewrap` and the AI you want to use (`claude`, or a local server).

```sh
git clone https://github.com/javilatte/ai-console.git && cd ai-console
python3 -I _tools/portal-user.py add <username>   # you type the password and scan the TOTP
python3 -I _web/server.py                          # http://127.0.0.1:4747/
```

To run the portal and the runner apart, behind Cloudflare or over Tailscale, follow `_sync/despliegue.md`. The threat model and what is left unprotected are in `_web/CONTEXT.md` and `_meta/seguridad.md`.

## Two folders

AI Console is the product. **Your own things** (memory, projects, settings and secrets) live in another folder that you point it to:

```sh
AICONSOLE_HOME=~/my-folder python3 -I _web/server.py
```

If you have a file with the same name as a default one (an assistant, an agent, a skill, a template), yours wins. Inside a console, your folder is `/optimia` and the product is `/aiconsole`, both read-only. Without the variable, both are this same folder.

## What is in the repo

| Folder | What it holds |
|---|---|
| `_web/` | The console: server, portal↔runner link, sandbox, consoles, interface and its tests |
| `flujos/`, `agentes/`, `asistentes/` | How work is done: the path of a task, the roles, the scripts that open the consoles |
| `skills/`, `comandos/` | Skills in the Agent Skills format and commands (partly third-party, with their licences) |
| `aprendizaje/` | The learning protocol and the structure of the concept map |
| `memoria/` | Default values for how work is done; yours go in your own folder |
| `_tools/` | Dependency-free scripts: checks, sync, users, secret scanner |
| `_sync/`, `_meta/` | Deployment templates and design, security and sync documents |

## Development

```sh
python3 -I _tools/check.py                 # structure, links, skills, secrets and all tests
cd _web && python3 -m unittest discover    # the web tests only
python3 -I _tools/scan-public.py .         # before publishing: is anything personal left?
```

Repo rules: commits in English as `type(scope): summary`, with no attribution to any AI; code, comments and tests in English, interface text in Spanish; the interface follows Apple's Human Interface Guidelines; no network dependencies at run time (third-party code goes inside `_web/static/vendor/` with its licence and a `SOURCE.md`).

## Credits

AI Console is based on [RinDig/icm-architect](https://github.com/RinDig/icm-architect) (MIT) and the Interpretable Context Methodology behind it (Van Clief and McDermott, [arXiv:2603.16021](https://arxiv.org/abs/2603.16021)): the workspace is a folder structure where each stage of a flow has its own `CONTEXT.md` contract. The link and path checker in `_tools/vendor-icm/` is copied unmodified from that repo, with its licence.

## Licence

[MIT](LICENSE). Third-party skills, agents and resources keep their own licences (see each `LICENSE` and `SOURCE.md`).
