"""Toolchains for the sandboxed consoles: the tools a project needs, found on THIS computer and mounted
read-only, so a console can build and test the project and not just edit it.

The sandbox only has /usr. A project that needs node, a JDK, the Android SDK or cargo would be useless there.
Each project is inspected (package.json, build.gradle, Cargo.toml...) and the matching tools are mounted at
the same path they have on the host, so absolute paths inside configs (local.properties sdk.dir) keep working.

Rules that keep this safe:
  * Tools are read-only. Nothing in them can be changed from inside.
  * Only the tool folder is mounted, never its parent: ~/Android/Sdk yes, ~/Android (which holds the signing
    keys) no. Everything goes through sandbox.refused() as well.
  * Caches (npm, gradle, cargo, pip, go) are NOT taken from your home, where they can hold tokens. Each
    project gets its own writable cache in the portal data, mounted at /cache. The first build downloads.
  * Signing keys, ~/.npmrc, ~/.gradle/gradle.properties and the like are never visible, so a console can run
    debug builds and tests but cannot sign a release. That is deliberate.
"""
import json
import os
import stat
import re
import shutil
import tomllib
from pathlib import Path
from types import SimpleNamespace

CACHE = "/cache"


def _version_key(name):
    return [int(n) for n in re.findall(r"\d+", name)] or [0]


def _has(project, *names):
    return any((project / n).exists() for n in names)


def _read(path):
    """Text of a regular file (never a link, FIFO or device: a console can plant one and block this process)."""
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        return os.read(fd, 200_000).decode("utf-8", "replace")
    except OSError:
        return ""
    finally:
        if fd is not None:
            os.close(fd)


def _first_dir(candidates):
    for c in candidates:
        c = Path(os.path.expanduser(str(c)))
        if c.is_dir():
            return c.resolve()
    return None


FRAMEWORKS = [
    ("vue", "Vue"), ("nuxt", "Nuxt"), ("react", "React"), ("next", "Next.js"), ("@angular/core", "Angular"),
    ("svelte", "Svelte"), ("@sveltejs/kit", "SvelteKit"), ("astro", "Astro"), ("solid-js", "Solid"), ("vite", "Vite"),
    ("express", "Express"), ("@nestjs/core", "NestJS"), ("typescript", "TypeScript"), ("electron", "Electron"),
    ("vitest", "Vitest"), ("jest", "Jest"), ("playwright", "Playwright"), ("@playwright/test", "Playwright"),
]


def _package(project):
    try:
        data = json.loads(_read(project / "package.json") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _frameworks(project):
    pkg = _package(project)
    deps = {k: 1 for key in ("dependencies", "devDependencies") if isinstance(pkg.get(key), dict) for k in pkg[key]}
    names = []
    for key, label in FRAMEWORKS:
        if key in deps and label not in names:
            names.append(label)
    if "TypeScript" not in names and _has(project, "tsconfig.json"):
        names.append("TypeScript")
    return names


NODE_ENV = {
    "npm_config_cache": f"{CACHE}/npm", "npm_config_prefix": f"{CACHE}/npm-global", "COREPACK_HOME": f"{CACHE}/corepack",
    "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0", "YARN_CACHE_FOLDER": f"{CACHE}/yarn", "npm_config_store_dir": f"{CACHE}/pnpm",
    "PLAYWRIGHT_BROWSERS_PATH": f"{CACHE}/playwright", "CYPRESS_CACHE_FOLDER": f"{CACHE}/cypress",
}


def _node(project, home, env):
    if not _has(project, "package.json", ".nvmrc", ".node-version", "tsconfig.json"):
        return None
    label = " · ".join(["Node", *_frameworks(project)])
    common = dict(env=NODE_ENV, rel_path=["node_modules/.bin"], label=label, cache_path=[f"{CACHE}/npm-global/bin"])
    if (shutil_which("node") or "").startswith("/usr/"):
        return SimpleNamespace(ro=[], path=[], **common)
    versions = home / ".nvm" / "versions" / "node"
    if not versions.is_dir():
        return None
    found = sorted((d for d in versions.iterdir() if d.is_dir()), key=lambda d: _version_key(d.name))
    if not found:
        return None
    wanted = _read(project / ".nvmrc").strip().lstrip("v") or _read(project / ".node-version").strip().lstrip("v")
    pick = found[-1]
    if wanted:
        match = [d for d in found if d.name.lstrip("v") == wanted or d.name.lstrip("v").startswith(wanted + ".")]
        pick = match[-1] if match else pick
    return SimpleNamespace(ro=[pick], path=[pick / "bin"], **common)


def shutil_which(name):
    return shutil.which(name, path="/usr/local/bin:/usr/bin:/bin")


def _jvm(project, home, env):
    gradle_files = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "gradlew", "pom.xml")
    if not _has(project, *gradle_files):
        return None
    ro, path, out = [], [], {"GRADLE_USER_HOME": f"{CACHE}/gradle", "MAVEN_OPTS": f"-Dmaven.repo.local={CACHE}/maven"}
    java = _first_dir([env.get("JAVA_HOME"), home / "Android" / "jdk", home / ".sdkman" / "candidates" / "java" / "current"]) if not Path("/usr/lib/jvm").is_dir() else None
    if java:
        ro.append(java)
        path.append(java / "bin")
        out["JAVA_HOME"] = str(java)
    for gradle in sorted((home / "Android").glob("gradle-*"), key=lambda d: _version_key(d.name)) if (home / "Android").is_dir() else []:
        if gradle.is_dir() and not _has(project, "gradlew"):
            ro, path = ro + [gradle.resolve()], path + [gradle.resolve() / "bin"]
    text = " ".join(_read(f) for f in (project / "build.gradle", project / "build.gradle.kts", project / "app" / "build.gradle", project / "app" / "build.gradle.kts"))
    local = _read(project / "local.properties")
    if "com.android" in text or "android {" in text or "sdk.dir" in local:
        m = re.search(r"^sdk\.dir\s*=\s*(.+)$", local, re.M)
        # local.properties comes from the repo (or from a console), so its sdk.dir only counts if it names the
        # SDK this computer already has; otherwise it could ask for any folder to be mounted into the next console.
        trusted = [x for x in (env.get("ANDROID_HOME"), env.get("ANDROID_SDK_ROOT"), home / "Android" / "Sdk") if x]
        trusted_real = {Path(str(x)).expanduser().resolve() for x in trusted}
        asked = Path(m.group(1).strip()).expanduser().resolve() if m else None
        sdk = _first_dir([asked if asked in trusted_real else None, *trusted])
        if sdk:
            ro.append(sdk)
            out["ANDROID_HOME"] = out["ANDROID_SDK_ROOT"] = str(sdk)
            out["ANDROID_USER_HOME"] = f"{CACHE}/android"
            for tools in ("platform-tools", "cmdline-tools/latest/bin"):
                if (sdk / tools).is_dir():
                    path.append(sdk / tools)
    return SimpleNamespace(ro=ro, path=path, env=out) if ro or out else None


def _rust(project, home, env):
    if not _has(project, "Cargo.toml"):
        return None
    cargo, rustup = home / ".cargo", home / ".rustup"
    if not (cargo / "bin").is_dir() or not rustup.is_dir():
        return None
    return SimpleNamespace(ro=[cargo / "bin", rustup], path=[cargo / "bin"], env={"CARGO_HOME": f"{CACHE}/cargo", "RUSTUP_HOME": str(rustup)})


def _go(project, home, env):
    if not _has(project, "go.mod"):
        return None
    root = _first_dir(["/usr/local/go", home / "go-sdk", home / "sdk" / "go"])
    if not root and shutil_which("go"):
        return SimpleNamespace(ro=[], path=[], env={"GOPATH": f"{CACHE}/go", "GOCACHE": f"{CACHE}/go-build"})
    if not root:
        return None
    return SimpleNamespace(ro=[root], path=[root / "bin"], env={"GOPATH": f"{CACHE}/go", "GOCACHE": f"{CACHE}/go-build"})


def _python(project, home, env):
    if not _has(project, "pyproject.toml", "requirements.txt", "setup.py", "setup.cfg"):
        return None
    ro, path = [], []
    pyenv = home / ".pyenv"
    if pyenv.is_dir() and (project / ".venv").exists():
        ro.append(pyenv.resolve())  # a venv made with a pyenv python links to it
        path.append(pyenv / "shims")
    return SimpleNamespace(ro=ro, path=path, rel_path=[".venv/bin", "venv/bin"], env={"PIP_CACHE_DIR": f"{CACHE}/pip", "PYTHONDONTWRITEBYTECODE": "1", "UV_CACHE_DIR": f"{CACHE}/uv"})


def _system(*names):
    return [n for n in names if shutil_which(n)]


def _c(project, home, env):
    """C and C++ come from the system (gcc, make, gdb live in /usr); only what the project asks for is checked."""
    cmake = _has(project, "CMakeLists.txt")
    meson = _has(project, "meson.build")
    plain = _has(project, "Makefile", "makefile", "configure.ac", "configure", "GNUmakefile") or any(project.glob("*.c")) or any(project.glob("*.cpp")) or any(project.glob("src/*.c")) or any(project.glob("src/*.cpp"))
    if not (cmake or meson or plain):
        return None
    need = ["gcc", "make"] + (["cmake"] if cmake else []) + (["meson", "ninja"] if meson else [])
    if _system(*need) != need:
        return None  # reported as missing
    return SimpleNamespace(ro=[], path=[], env={"CCACHE_DIR": f"{CACHE}/ccache"}, label="C/C++ · " + ", ".join(need))


def _ruby(project, home, env):
    if not _has(project, "Gemfile", ".ruby-version"):
        return None
    ro, path = [], []
    if not shutil_which("ruby"):
        rb = _first_dir([home / ".rbenv", home / ".rvm"])
        if not rb:
            return None
        ro, path = [rb], [rb / "shims", rb / "bin"]
    return SimpleNamespace(ro=ro, path=path, cache_path=[f"{CACHE}/gem/bin"], env={"GEM_HOME": f"{CACHE}/gem", "BUNDLE_PATH": f"{CACHE}/bundle", "BUNDLE_USER_HOME": f"{CACHE}/bundle-home"}, label="Ruby")


def _php(project, home, env):
    if not _has(project, "composer.json"):
        return None
    if not shutil_which("php"):
        return None
    return SimpleNamespace(ro=[], path=[], rel_path=["vendor/bin"], env={"COMPOSER_HOME": f"{CACHE}/composer"}, label="PHP")


def _dotnet(project, home, env):
    if not (any(project.glob("*.csproj")) or any(project.glob("*.sln")) or any(project.glob("*.fsproj")) or _has(project, "global.json")):
        return None
    root = _first_dir([env.get("DOTNET_ROOT"), home / ".dotnet", "/usr/share/dotnet"])
    if not root and shutil_which("dotnet"):
        root = None
    elif not root:
        return None
    e = {"DOTNET_CLI_HOME": f"{CACHE}/dotnet", "NUGET_PACKAGES": f"{CACHE}/nuget", "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}
    if root and not str(root).startswith("/usr/"):
        e["DOTNET_ROOT"] = str(root)
        return SimpleNamespace(ro=[root], path=[root], env=e, label=".NET")
    return SimpleNamespace(ro=[], path=[], env=e, label=".NET")


def _deno(project, home, env):
    if not _has(project, "deno.json", "deno.jsonc", "deno.lock"):
        return None
    d = home / ".deno"
    if not (d / "bin").is_dir():
        return None
    return SimpleNamespace(ro=[d / "bin"], path=[d / "bin"], env={"DENO_DIR": f"{CACHE}/deno"}, label="Deno")


def _bun(project, home, env):
    if not _has(project, "bun.lockb", "bun.lock", "bunfig.toml"):
        return None
    d = home / ".bun"
    if not (d / "bin").is_dir():
        return None
    return SimpleNamespace(ro=[d / "bin"], path=[d / "bin"], env={"BUN_INSTALL_CACHE_DIR": f"{CACHE}/bun"}, label="Bun")


LABELS = {"java": "Java · Kotlin · Android", "rust": "Rust", "go": "Go", "python": "Python"}
TOOLCHAINS = [("node", _node), ("deno", _deno), ("bun", _bun), ("java", _jvm), ("c", _c), ("rust", _rust), ("go", _go), ("python", _python), ("ruby", _ruby), ("php", _php), ("dotnet", _dotnet)]


class Toolchains:
    """Decides which tool folders a project's console gets."""

    def __init__(self, home=None, config_path=None, host_env=None):
        self.home = Path(home or Path.home())
        self.config_path = Path(config_path) if config_path else None
        self.host_env = dict(os.environ if host_env is None else host_env)

    def settings(self, slug):
        if not self.config_path or not self.config_path.exists():
            return {}
        return tomllib.loads(self.config_path.read_text()).get("proyectos", {}).get(slug, {})

    def plan(self, project, slug):
        """What to mount for this project: ro folders, extra PATH entries, environment, names found."""
        out = SimpleNamespace(ro=[], path=[], rel_path=[], env={}, found=[], missing=[], labels={})
        if project is None:
            return out
        project = Path(project)
        cfg = self.settings(slug)
        if cfg.get("herramientas", True) is False:
            return out
        skip = set(cfg.get("sin", []))
        for name, detect in TOOLCHAINS:
            if name in skip:
                continue
            try:
                tc = detect(project, self.home, self.host_env)
            except OSError:
                tc = None
            if tc is None:
                if self._wanted(name, project):
                    out.missing.append(name)
                continue
            out.found.append(name)
            out.ro += tc.ro
            out.path += tc.path + list(getattr(tc, "cache_path", []))
            out.rel_path += getattr(tc, "rel_path", [])
            out.env.update(tc.env)
            out.labels[name] = getattr(tc, "label", LABELS.get(name, name))
        return out

    @staticmethod
    def _wanted(name, project):
        marks = {"node": ("package.json",), "deno": ("deno.json", "deno.jsonc"), "bun": ("bun.lockb", "bun.lock"), "java": ("build.gradle", "build.gradle.kts", "pom.xml"),
                 "c": ("CMakeLists.txt", "meson.build", "Makefile"), "rust": ("Cargo.toml",), "go": ("go.mod",), "python": (), "ruby": ("Gemfile",), "php": ("composer.json",), "dotnet": ("global.json",)}
        return _has(project, *marks[name])
