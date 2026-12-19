<p align="center">
  <img src="_web/static/icon.svg" width="96" height="96" alt="AI Console">
</p>

<h1 align="center">AI Console</h1>

<p align="center">
  Teach your AI how you work, and keep that knowledge in a folder you own.<br>
  <sub>A plain-markdown folder of rules, flows, agents and skills that any AI that reads files can use, synced with Git, plus a small self-hosted web to read and edit it from any device.</sub>
</p>

<p align="center">
  <sub>Based on <a href="https://github.com/RinDig/icm-architect">RinDig/icm-architect</a>, which turns a folder structure into an agent's architecture.</sub>
</p>

---

## What it is

1. **A folder that teaches the AI to work like you.** Rules, flows (how a code task is done, with a stop for your approval and one to check you understood), agents (planner, implementer, verifier…), skills and a map of what you are learning. They are `markdown` files, so Claude, Gemini or a local model can use them. The folder is the single source of truth, and it works without the web.
2. **A small web to look after it.** Read, search and edit the folder, see the knowledge map and its debt, apply the changes an agent proposed, and see the state of Git. It does not run agents, consoles or commands.

> The interface and the bundled flows, agents and docs are written in Spanish. The code, comments, tests and commit messages are in English.

## What the web does

- **Read and edit** markdown, TOML, JSON, YAML and text. Never code, third-party files or generated ones.
- **Git is the sync.** Before you edit, it pulls what your other computers saved. When you save, it commits that file alone with a Conventional Commit message and pushes. If something clashes, it stops, shows the files and changes nothing: you resolve it by hand.
- **Knowledge.** A map of concepts with its debt ("the AI did this and you don't understand it yet") and what is due for review.
- **Proposals.** Agents leave changes in `_propuestas/`; you read them and apply or discard them. Changes to rules are flagged.
- **Sign-in:** username, password and TOTP code, or a passkey. Light, dark or automatic theme. Works on a phone.

## How it fits together

```
   your phone / browser                        your machine (with the folder)
   ────────────────────                        ──────────────────────────────
          HTTPS                                  ┌──────────────────────────┐
   ┌──────────────┐   signed link (HMAC)         │  runner                  │
   │    portal    │ ◄──────────────────────────  │  the folder and its Git  │
   │ login + page │   opened by the runner       │                          │
   └──────────────┘                              └──────────────────────────┘
```

- **One machine:** `--role both` (the default), and you sign in through `localhost`.
- **Portal and runner apart:** the portal (login and page) can live on an exposed server; the runner, at home, **connects out to it** and opens no port. The portal can only ask for a closed list of editor calls, never "run this".

## Getting started (one machine)

You need Python 3.11+ and Git. Node is only needed to change the interface (see Development).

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

If you have a file with the same name as a default one (an agent, a skill, a template), yours wins. Without the variable, both are this same folder.

## What is in the repo

| Folder | What it holds |
|---|---|
| `_web/` | The web: server, portal↔runner link, Git sync, the interface (`ui/` sources, `static/` built) and its tests |
| `flujos/`, `agentes/`, `asistentes/` | How work is done: the path of a task, the roles, the fixed scripts for an AI session |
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

The interface is React, Tailwind and [Spell UI](https://spell.sh) components, built with Vite. The built files in `_web/static/` are committed, so the server stays standard-library Python and no machine that serves it needs Node. After changing `_web/ui/src/`:

```sh
cd _web/ui && npm ci && npm run build      # writes _web/static/
npm run dev                                # live reload, with /api sent to a server on :4747
```

Repo rules: commits in English as `type(scope): summary`, with no attribution to any AI; code, comments and tests in English, interface text in Spanish; the interface follows Apple's Human Interface Guidelines; no network dependencies at run time (fonts and code are served by the server itself). Spell components are copied into `_web/ui/src/components/spell/` with their source in a header and changed there as our own code.

## Credits

AI Console is based on [RinDig/icm-architect](https://github.com/RinDig/icm-architect) (MIT) and the Interpretable Context Methodology behind it (Van Clief and McDermott, [arXiv:2603.16021](https://arxiv.org/abs/2603.16021)): the workspace is a folder structure where each stage of a flow has its own `CONTEXT.md` contract. The link and path checker in `_tools/vendor-icm/` is copied unmodified from that repo, with its licence.

## Licence

[MIT](LICENSE). Third-party skills, agents and resources keep their own licences (see each `LICENSE` and `SOURCE.md`). The Geist fonts are under the SIL Open Font License (`_web/ui/LICENSES/geist-OFL.txt`).
