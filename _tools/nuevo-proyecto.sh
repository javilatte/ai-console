#!/usr/bin/env bash
# Create a project from the template.   _tools/nuevo-proyecto.sh <slug>
set -euo pipefail
cd "$(dirname "$0")/.."
slug="${1:-}"
[[ "$slug" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || { echo "usage: nuevo-proyecto.sh <slug>   (kebab-case)"; exit 2; }
[ -e "proyectos/$slug" ] && { echo "proyectos/$slug already exists"; exit 1; }
cp -r proyectos/_plantilla "proyectos/$slug"
sed -i "s/{slug}/$slug/g" "proyectos/$slug/PROYECTO.md"
mkdir -p _local
touch _local/rutas.toml
grep -q '^\[rutas\]' _local/rutas.toml || echo '[rutas]' >> _local/rutas.toml
echo "$slug = \"pendiente\"" >> _local/rutas.toml
echo "created proyectos/$slug. Fill PROYECTO.md and set its path in _local/rutas.toml"
