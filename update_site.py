#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
update_site.py — Atualiza o branch gh-pages com:
  1. Cópia de utilities/ → site/utilities/  (com injeção de nav badge)
  2. Injeção de metadados (SEO, Acessibilidade, HTTPS, CSS vars)
  3. Geração de site/search_index.json       (corpus BM25)
  4. Geração de site/main.html               (índice premium com Okapi BM25)
  5. Commit e push automático para gh-pages (opcional)

Autor: Rafael Passos Domingues (Refatorado para Python em 2026-06-27)
"""

import os
import sys
import re
import json
import shutil
import hashlib
import argparse
import subprocess
from datetime import datetime
from pathlib import Path

# Configurações globais padrão
BRANCH = "gh-pages"
SITE_URL = "https://passosdomingues.github.io/webappshowcase/site/main.html"
BASE_URL = SITE_URL.rsplit('/', 1)[0]  # → https://passosdomingues.github.io/webappshowcase/site

# Cores para terminal
COLOR_INFO = "\033[92m"     # Verde
COLOR_WARN = "\033[93m"     # Amarelo
COLOR_ERROR = "\033[91m"    # Vermelho
COLOR_SUCCESS = "\033[96m"  # Ciano
COLOR_RESET = "\033[0m"

# Argumentos globais (preenchidos no main)
args = None


def log(level, message):
    if args and args.quiet and level == "INFO":
        return
    
    timestamp = datetime.now().strftime("%H:%M:%S")
    if level == "INFO":
        color, sym = COLOR_INFO, "ℹ "
    elif level == "WARN":
        color, sym = COLOR_WARN, "⚠ "
    elif level == "ERROR":
        color, sym = COLOR_ERROR, "✖ "
    elif level == "SUCCESS":
        color, sym = COLOR_SUCCESS, "✔ "
    else:
        color, sym = "", "  "

    print(f"{color}[{timestamp}] {sym}{message}{COLOR_RESET}", file=sys.stderr if level == "ERROR" else sys.stdout)


def die(message):
    log("ERROR", message)
    sys.exit(1)


def verificar_dependencias():
    log("INFO", "Verificando dependências...")
    missing = []
    for dep in ["git"]:
        if not shutil.which(dep):
            missing.append(dep)
    if missing:
        die(f"Dependências ausentes: {', '.join(missing)}")
    log("SUCCESS", "Todas as dependências presentes.")


def extract_title(html_content, filepath):
    # 1. <title>...</title>
    title_match = re.search(r'<title>(.*?)</title>', html_content, re.IGNORECASE | re.DOTALL)
    if title_match:
        title = re.sub(r'<[^>]+>', '', title_match.group(1)).strip()
        if title:
            return title
            
    # 2. <meta name="description" content="...">
    desc_match = re.search(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']', html_content, re.IGNORECASE)
    if desc_match:
        title = desc_match.group(1).strip()
        if title:
            return title

    # 3. <h1>...</h1>
    h1_match = re.search(r'<h1[^>]*>(.*?)</h1>', html_content, re.IGNORECASE | re.DOTALL)
    if h1_match:
        title = re.sub(r'<[^>]+>', '', h1_match.group(1)).strip()
        if title:
            return title

    # 4. Filename title-ized
    name = filepath.stem
    name = re.sub(r'[-_]+', ' ', name)
    return name.title().strip()


def extract_description(html_content):
    # 1. <meta name="description" content="...">
    desc_match = re.search(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']', html_content, re.IGNORECASE)
    if desc_match:
        desc = desc_match.group(1).strip()
        if desc:
            return desc
            
    # 2. <!-- desc: ... -->
    desc_comment = re.search(r'<!--\s*desc:\s*(.*?)\s*-->', html_content, re.IGNORECASE)
    if desc_comment:
        desc = desc_comment.group(1).strip()
        if desc:
            return desc

    # 3. <p>...</p>
    p_match = re.search(r'<p[^>]*>(.*?)</p>', html_content, re.IGNORECASE | re.DOTALL)
    if p_match:
        desc = re.sub(r'<[^>]+>', '', p_match.group(1)).strip()
        desc = re.sub(r'\s+', ' ', desc)
        if desc:
            if len(desc) >= 120:
                desc = desc[:117] + "…"
            return desc
            
    return "Clique para visualizar este projeto."


def extract_category(html_content, filepath):
    # 1. <meta name="category" content="...">
    cat_match = re.search(r'<meta\s+name=["\']category["\']\s+content=["\'](.*?)["\']', html_content, re.IGNORECASE)
    if cat_match:
        cat = cat_match.group(1).strip()
        if cat:
            return cat
            
    # 2. <!-- category: ... -->
    cat_comment = re.search(r'<!--\s*category:\s*(.*?)\s*-->', html_content, re.IGNORECASE)
    if cat_comment:
        cat = cat_comment.group(1).strip()
        if cat:
            return cat

    # 3. <meta name="keywords" content="..."> (first keyword)
    kw_match = re.search(r'<meta\s+name=["\']keywords["\']\s+content=["\'](.*?)["\']', html_content, re.IGNORECASE)
    if kw_match:
        kws = kw_match.group(1).split(',')
        if kws and kws[0].strip():
            return kws[0].strip()

    # 4. Parent dir name if it's not "utilities"
    parent_name = filepath.parent.name
    if parent_name and parent_name not in ["utilities", "site"]:
        return parent_name.replace('_', ' ').replace('-', ' ').title()

    return "Outros"


def extract_body_text(html_content):
    truncated = html_content[:50000]
    truncated = re.sub(r'<script[^>]*>.*?</script>', '', truncated, flags=re.IGNORECASE | re.DOTALL)
    truncated = re.sub(r'<style[^>]*>.*?</style>', '', truncated, flags=re.IGNORECASE | re.DOTALL)
    truncated = re.sub(r'<[^>]+>', '', truncated)
    truncated = re.sub(r'\s+', ' ', truncated).strip()
    return truncated[:2000]


def get_file_hash(filepath):
    h = hashlib.sha512()
    try:
        with open(filepath, 'rb') as f:
            while chunk := f.read(8192):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def get_file_size_human(filepath):
    try:
        size = filepath.stat().st_size
        if size < 1024:
            return f"{size}B"
        elif size < 1048576:
            return f"{size // 1024}KB"
        else:
            return f"{size // 1048576}MB"
    except Exception:
        return "0B"


def get_file_mtime_human(filepath):
    try:
        mtime = filepath.stat().st_mtime
        return datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return "N/A"


def _svg_icon(paths, size=18):
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.65" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{paths}</svg>'
    )


ICONS_SVG = {
    "plane": _svg_icon('<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>'),
    "doc": _svg_icon('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/>'),
    "bus": _svg_icon('<rect x="4" y="3" width="16" height="14" rx="2"/><path d="M4 11h16M8 17v3M16 17v3M8 14h.01M16 14h.01"/>'),
    "health": _svg_icon('<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>'),
    "paw": _svg_icon('<circle cx="11" cy="4" r="2"/><circle cx="18" cy="8" r="2"/><circle cx="20" cy="16" r="2"/><path d="M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.045Q6.52 17.48 4.46 16.84A3.5 3.5 0 0 1 5.5 10Z"/>'),
    "bolt": _svg_icon('<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>'),
    "cart": _svg_icon('<circle cx="9" cy="21" r="1"/><circle cx="20" cy="21" r="1"/><path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6"/>'),
    "leaf": _svg_icon('<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>'),
    "qr": _svg_icon('<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM20 14v.01M20 20h.01M17 20h.01"/>'),
    "car": _svg_icon('<path d="M5 17H3v-5l2-5h14l2 5v5h-2"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/><path d="M9 17h6"/>'),
    "shield": _svg_icon('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'),
    "radio": _svg_icon('<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5M19.1 4.9C23 8.8 23 15.2 19.1 19.1"/><circle cx="12" cy="12" r="2"/>'),
    "chart": _svg_icon('<path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/>'),
    "dna": _svg_icon('<path d="M2 15c6.667-6 13.333 0 20-6M9 22c1.798-1.998 2.518-3.995 2.807-5.993M15 2c-1.798 1.998-2.518 3.995-2.807 5.993"/><path d="m17 6-2.5-2.5M14 8l-1-1M7 18l2.5 2.5M3.5 14.5l.5.5M20 9l.5.5M6.5 12.5l1 1M16.5 10.5l1 1M10 16l1.5 1.5"/>'),
    "orbit": _svg_icon('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'),
    "cpu": _svg_icon('<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/>'),
    "cube": _svg_icon('<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="m3.27 6.96 8.73 5.05 8.73-5.05M12 22.08V12"/>'),
    "code": _svg_icon('<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>'),
    "film": _svg_icon('<rect x="2" y="2" width="20" height="20" rx="2.18"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>'),
    "scale": _svg_icon('<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM2 16l3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM7 21h10M12 3v18M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>'),
    "calendar": _svg_icon('<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>'),
    "map": _svg_icon('<polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/><line x1="8" y1="2" x2="8" y2="18"/><line x1="16" y1="6" x2="16" y2="22"/>'),
    "compass": _svg_icon('<circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>'),
    "layers": _svg_icon('<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>'),
    "mic": _svg_icon('<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/>'),
    "list": _svg_icon('<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>'),
    "box": _svg_icon('<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>'),
    "gem": _svg_icon('<polygon points="6 3 18 3 22 9 12 22 2 9"/><path d="M2 9h20M12 22 8 9l4-6 4 6-4 13z"/>'),
    "app": _svg_icon('<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>'),
}


def choose_icon(filename, category):
    key = f"{filename} {category}".lower()
    if any(x in key for x in ["gelo-negro", "jato", "caca", "aviao", "flight", "jet"]): return "plane"
    if any(x in key for x in ["pdf", "buscacontexto", "document", "imposto", "renda", "guia"]): return "doc"
    if any(x in key for x in ["bushour", "onibus", "bus", "hora"]): return "bus"
    if any(x in key for x in ["doctor", "cras", "nurse", "denta", "dengue", "fit", "fitness"]): return "health"
    if any(x in key for x in ["dog", "dogguest", "pawgel", "patas"]): return "paw"
    if any(x in key for x in ["supermercado", "compras", "mercado", "planejamercado", "confere", "comanda", "marmit", "encomend"]): return "cart"
    if any(x in key for x in ["plant", "agricultura", "cerne", "semente"]): return "leaf"
    if any(x in key for x in ["qr", "pix"]): return "qr"
    if any(x in key for x in ["revisao", "carro", "auto", "veiculo", "parking", "blueparking", "motoboy"]): return "car"
    if any(x in key for x in ["ronda", "seguranca"]): return "shield"
    if any(x in key for x in ["radio", "retro", "radar"]): return "radio"
    if any(x in key for x in ["invest", "financ", "startup", "trl", "crl"]): return "chart"
    if any(x in key for x in ["algoritmo", "genoma", "ciencia"]): return "dna"
    if any(x in key for x in ["orbita", "estrela", "via.lactea", "innova", "lens"]): return "compass"
    if any(x in key for x in ["persona", "llm", "ai", "ia", "oraculo", "bot"]): return "cpu"
    if any(x in key for x in ["3d", "cnc", "escultor", "sculpt", "pedreiro", "construc"]): return "cube"
    if any(x in key for x in ["git", "command", "dev", "horizon"]): return "code"
    if "teleprompter" in key: return "film"
    if any(x in key for x in ["juris", "juridico"]): return "scale"
    if any(x in key for x in ["horario", "ensino", "geracconvite", "convite"]): return "calendar"
    if "peregrin" in key: return "map"
    if any(x in key for x in ["meet", "motions", "evento"]): return "mic"
    if any(x in key for x in ["prevmax", "maturit", "plano"]): return "list"
    if "essence" in key: return "gem"
    if "barber" in key: return "layers"
    return "app"


def run_git(args_list, cwd=None, capture=False):
    res = subprocess.run(args_list, cwd=cwd, text=True, capture_output=capture)
    if res.returncode != 0:
        err = res.stderr if capture else f"exit code {res.returncode}"
        raise RuntimeError(f"Git command {' '.join(args_list)} failed: {err}")
    return res.stdout if capture else None


def build_site(repo_path):
    src_dir = repo_path / "utilities"
    dest_dir = repo_path / "site"
    util_dir = dest_dir / "utilities"
    
    log("INFO", "Recriando pasta 'site'...")
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    util_dir.mkdir(parents=True, exist_ok=True)
    log("SUCCESS", "Pasta 'site' preparada.")

    # 1. Copiar utilities/ para site/utilities/
    log("INFO", f"Copiando '{src_dir}' → '{util_dir}'...")
    if not src_dir.exists():
        die(f"Diretório fonte '{src_dir}' não encontrado.")
    
    # Copiar todos os arquivos mantendo estrutura
    for item in src_dir.rglob("*"):
        if item.is_file():
            rel_path = item.relative_to(src_dir)
            dest_file = util_dir / rel_path
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest_file)
    log("SUCCESS", "Cópia concluída.")

    # 2. Injetar nav badge e aplicar melhorias nos HTMLs copiados
    log("INFO", "Injetando nav badges e melhorando metadados batch...")
    
    badge_style = '<style>.ag-nav-back{position:fixed;top:12px;left:12px;z-index:9999;background:rgba(255,255,255,.92);color:#1f2328;border:1px solid #d0d7de;border-radius:6px;padding:.38rem .75rem;font-size:.78rem;font-family:Inter,system-ui,sans-serif;font-weight:600;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;gap:.35rem;box-shadow:0 2px 8px rgba(31,35,40,.08);backdrop-filter:blur(6px);transition:background .15s,border-color .15s,color .15s}.ag-nav-back:hover{background:#f6f8fa;border-color:#0969da;color:#0969da}</style>'
    badge_html = f'<a href="{BASE_URL}/main.html" class="ag-nav-back" aria-label="Voltar ao índice"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>Índice</a>'
    inject = f"{badge_style}{badge_html}"

    fixed_meta = 0
    fixed_noopener = 0
    fixed_cssvars = 0
    badge_count = 0

    for file_path in util_dir.rglob("*.html"):
        if file_path.name == "main.html":
            continue

        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            changed = False

            # Injetar nav badge antes de </body> ou no final
            body_match = re.search(r'</body>', content, re.IGNORECASE)
            if body_match:
                start, end = body_match.span()
                content = content[:start] + inject + "\n" + content[start:]
            else:
                content = content + f"\n\n{inject}\n"
            badge_count += 1
            changed = True

            # SEO: Meta description se ausente
            if not re.search(r'<meta\s+name=["\']description["\']', content, re.IGNORECASE):
                desc = extract_description(content)
                meta_tag = f'\n  <meta name="description" content="{desc}"/>'
                
                # Injetar após viewport ou charset
                m_viewport = re.search(r'(<meta\s+name=["\']viewport["\'][^>]*>)', content, re.IGNORECASE)
                if m_viewport:
                    _, end = m_viewport.span()
                    content = content[:end] + meta_tag + content[end:]
                    fixed_meta += 1
                else:
                    m_charset = re.search(r'(<meta\s+charset[^>]*>)', content, re.IGNORECASE)
                    if m_charset:
                        _, end = m_charset.span()
                        content = content[:end] + meta_tag + content[end:]
                        fixed_meta += 1
                    else:
                        m_head = re.search(r'<head[^>]*>', content, re.IGNORECASE)
                        if m_head:
                            _, end = m_head.span()
                            content = content[:end] + meta_tag + content[end:]
                            fixed_meta += 1

            # Acessibilidade / Segurança: target="_blank" sem rel="noopener"
            # Vamos substituir links de forma precisa
            def link_replacer(match):
                nonlocal fixed_noopener, changed
                tag = match.group(0)
                if re.search(r'target=["\']_blank["\']', tag, re.IGNORECASE):
                    if not re.search(r'rel=["\']noopener', tag, re.IGNORECASE):
                        fixed_noopener += 1
                        changed = True
                        if tag.endswith('/>'):
                            return tag[:-2] + ' rel="noopener noreferrer"/>'
                        else:
                            return tag[:-1] + ' rel="noopener noreferrer">'
                return tag

            new_content = re.sub(r'<a\b[^>]*>', link_replacer, content, flags=re.IGNORECASE)
            if new_content != content:
                content = new_content
                changed = True

            # CSS vars fallback no :root se ausente e tiver <style>
            if ':root' not in content and '<style' in content:
                root_css = '\n  :root{--primary:#4f46e5;--accent:#f59e0b;--bg:#f1f5f9;--surface:#fff;--text:#1e293b;--text-2:#64748b;--border:#e2e8f0;font-family:system-ui,sans-serif}'
                m_style = re.search(r'(<style[^>]*>)', content, re.IGNORECASE)
                if m_style:
                    _, end = m_style.span()
                    content = content[:end] + root_css + content[end:]
                    fixed_cssvars += 1
                    changed = True

            # Forçar HTTPS em links comuns de CDN/fonts
            replacements = {
                'http://fonts.googleapis.com': 'https://fonts.googleapis.com',
                'http://fonts.gstatic.com': 'https://fonts.gstatic.com',
                'http://cdnjs.cloudflare.com': 'https://cdnjs.cloudflare.com',
                'http://cdn.jsdelivr.net': 'https://cdn.jsdelivr.net'
            }
            for http_url, https_url in replacements.items():
                if http_url in content:
                    content = content.replace(http_url, https_url)
                    changed = True

            if changed:
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(content)

        except Exception as e:
            log("WARN", f"Falha ao processar arquivo {file_path.name}: {e}")

    log("SUCCESS", f"Injeção de nav badges concluída em {badge_count} arquivo(s).")
    log("SUCCESS", f"Batch: +{fixed_meta} meta desc | +{fixed_noopener} noopener | +{fixed_cssvars} CSS vars")

    # 3. Gerar site/search_index.json
    log("INFO", "Gerando 'site/search_index.json'...")
    index_file = dest_dir / "search_index.json"
    projects_list = []

    # Encontrar e ordenar todos os HTMLs em site/utilities/
    html_files = sorted(list(util_dir.rglob("*.html")))

    for f_path in html_files:
        if f_path.name == "main.html":
            continue

        try:
            with open(f_path, "r", encoding="utf-8", errors="ignore") as f:
                html_data = f.read()

            rel_path = f_path.relative_to(dest_dir)
            p_id = f_path.stem
            title = extract_title(html_data, f_path)
            desc = extract_description(html_data)
            cat = extract_category(html_data, f_path)
            body = extract_body_text(html_data)
            href = f"{BASE_URL}/{rel_path.as_posix()}"
            sha_full = get_file_hash(f_path)
            sha_short = sha_full[:16]
            size_hum = get_file_size_human(f_path)

            projects_list.append({
                "id": p_id,
                "title": title,
                "description": desc,
                "category": cat,
                "path": href,
                "bodyText": body,
                "sha512": sha_full,
                "sha512Short": sha_short,
                "size": size_hum
            })
        except Exception as e:
            log("WARN", f"Falha ao indexar {f_path.name}: {e}")

    try:
        with open(index_file, "w", encoding="utf-8") as f:
            json.dump(projects_list, f, ensure_ascii=False, indent=2)
        log("SUCCESS", "'site/search_index.json' gerado com sucesso.")
    except Exception as e:
        die(f"Erro ao salvar arquivo de índice JSON: {e}")

    # 4. Gerar site/main.html (com BM25 inline)
    log("INFO", "Gerando 'site/main.html'...")
    main_file = dest_dir / "main.html"

    # Preparar a lista compactada dos projetos para inserir diretamente no Javascript
    projects_js_list = []
    for f_path in html_files:
        if f_path.name == "main.html":
            continue

        try:
            with open(f_path, "r", encoding="utf-8", errors="ignore") as f:
                html_data = f.read()

            rel_path = f_path.relative_to(dest_dir)
            p_id = f_path.stem
            title = extract_title(html_data, f_path)
            desc = extract_description(html_data)
            cat = extract_category(html_data, f_path)
            icon = choose_icon(rel_path.as_posix(), cat)
            lastmod = get_file_mtime_human(f_path)
            mtime = int(f_path.stat().st_mtime)
            href = f"{BASE_URL}/{rel_path.as_posix()}"
            sha_full = get_file_hash(f_path)
            sha_short = sha_full[:16]
            size_hum = get_file_size_human(f_path)

            projects_js_list.append({
                "id": p_id,
                "title": title,
                "description": desc,
                "category": cat,
                "icon": icon,
                "path": href,
                "lastModified": lastmod,
                "mtime": mtime,
                "sha512Short": sha_short,
                "sha512": sha_full,
                "size": size_hum
            })
        except Exception as e:
            log("WARN", f"Falha ao adicionar projeto no index HTML: {e}")

    # Escrever site/main.html usando template
    try:
        with open(main_file, "w", encoding="utf-8") as f:
            # Cabeçalho HTML + CSS
            f.write("""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta name="description" content="Coleção de utilitários e projetos HTML interativos — Rafael Passos Domingues"/>
  <meta name="author" content="Rafael Passos Domingues"/>
  <meta name="theme-color" content="#ffffff"/>
  <title>Simple Utility App Suite</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root{
      color-scheme:light;
      --primary:#0969da;
      --primary-hover:#0550ae;
      --primary-soft:#eff6ff;
      --bg:#f6f8fa;
      --surface:#ffffff;
      --surface-2:#f8fafc;
      --border:#d8dee4;
      --border-soft:#e8edf2;
      --text:#1f2328;
      --text-2:#57606a;
      --text-3:#6e7781;
      --ok:#1a7f37;
      --ok-soft:#dafbe1;
      --radius-sm:6px;
      --radius-md:10px;
      --shadow-xs:0 1px 2px rgba(31,35,40,.04);
      --shadow-sm:0 3px 10px rgba(31,35,40,.06);
      --font:'Inter',-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
      --mono:'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,monospace;
    }
    *,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
    html{scroll-behavior:smooth}
    body{font-family:var(--font);background:var(--bg);color:var(--text);min-height:100vh;display:flex;flex-direction:column;-webkit-font-smoothing:antialiased}

    /* Header */
    header{background:var(--surface);border-bottom:1px solid var(--border);padding:1.5rem 1.25rem}
    .header-inner{max-width:1160px;margin:0 auto;display:flex;align-items:flex-end;justify-content:space-between;gap:1.5rem;flex-wrap:wrap}
    .brand{display:flex;align-items:center;gap:.85rem}
    .brand-mark{width:40px;height:40px;border-radius:var(--radius-sm);background:var(--primary-soft);border:1px solid #cce0ff;color:var(--primary);display:flex;align-items:center;justify-content:center;flex-shrink:0}
    h1{font-size:clamp(1.3rem,2.6vw,1.7rem);font-weight:700;letter-spacing:-.025em;line-height:1.15;color:var(--text)}
    .subtitle{color:var(--text-2);font-size:.875rem;margin-top:.2rem}
    .hero-stats{display:flex;gap:1.25rem;align-items:center;flex-wrap:wrap}
    .stat-item{display:flex;flex-direction:column;align-items:flex-end;line-height:1.15}
    .stat-item strong{font-family:var(--mono);font-size:1.1rem;font-weight:600;color:var(--text)}
    .stat-item span{font-size:.7rem;text-transform:uppercase;letter-spacing:.06em;color:var(--text-3);margin-top:.15rem}
    .stat-sep{width:1px;height:28px;background:var(--border-soft)}

    /* Toolbar */
    .toolbar{max-width:1160px;width:100%;margin:1.25rem auto 0;padding:0 1.25rem;display:flex;flex-direction:column;gap:.75rem}
    .controls{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
    .search-wrap{position:relative;flex:1;min-width:220px}
    .search-wrap input{width:100%;height:38px;padding:0 4.2rem 0 2.35rem;border:1px solid var(--border);border-radius:var(--radius-sm);font-size:.875rem;font-family:var(--font);background:var(--surface);color:var(--text);transition:border-color .15s,box-shadow .15s}
    .search-wrap input::placeholder{color:var(--text-3)}
    .search-wrap input:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 3px rgba(9,105,218,.12)}
    .search-icon{position:absolute;left:.75rem;top:50%;transform:translateY(-50%);color:var(--text-3);display:flex;pointer-events:none}
    .search-kbd{position:absolute;right:.65rem;top:50%;transform:translateY(-50%);font-family:var(--mono);font-size:.68rem;color:var(--text-3);border:1px solid var(--border);border-radius:4px;padding:1px 5px;background:var(--surface-2);pointer-events:none}
    .search-wrap input:not(:placeholder-shown)~.search-kbd{display:none}
    .clear-btn{position:absolute;right:.5rem;top:50%;transform:translateY(-50%);background:none;border:none;color:var(--text-3);cursor:pointer;display:none;padding:4px;border-radius:4px}
    .clear-btn:hover{color:var(--text);background:var(--bg)}
    .search-wrap input:not(:placeholder-shown)~.clear-btn{display:flex}

    select{height:38px;padding:0 .8rem;border:1px solid var(--border);border-radius:var(--radius-sm);font-size:.84rem;font-family:var(--font);background:var(--surface);color:var(--text);cursor:pointer;transition:border-color .15s}
    select:focus{outline:none;border-color:var(--primary)}

    .view-toggle{display:inline-flex;border:1px solid var(--border);border-radius:var(--radius-sm);background:var(--surface);overflow:hidden;height:38px}
    .view-btn{border:0;background:transparent;color:var(--text-2);width:36px;display:flex;align-items:center;justify-content:center;cursor:pointer;transition:background .15s,color .15s}
    .view-btn+.view-btn{border-left:1px solid var(--border)}
    .view-btn:hover{background:var(--bg);color:var(--text)}
    .view-btn.active{background:var(--primary-soft);color:var(--primary)}

    /* Category pills */
    .pill-tabs{display:flex;gap:.35rem;flex-wrap:wrap}
    .pill{background:var(--surface);border:1px solid var(--border);color:var(--text-2);padding:.28rem .7rem;border-radius:999px;font-size:.76rem;font-weight:500;cursor:pointer;transition:all .15s;white-space:nowrap;font-family:var(--font)}
    .pill:hover{border-color:#8c959f;color:var(--text)}
    .pill.active{background:var(--primary);border-color:var(--primary);color:#fff}

    /* Stats bar */
    .stats-bar{display:flex;align-items:center;justify-content:space-between;font-size:.78rem;color:var(--text-2);gap:.5rem;flex-wrap:wrap;padding-top:.1rem}
    .bm25-badge{font-family:var(--mono);background:var(--surface);border:1px solid var(--border);color:var(--text-2);font-weight:500;padding:.14rem .5rem;border-radius:4px;font-size:.7rem}

    /* Main container */
    .container{max-width:1160px;width:100%;margin:0 auto;padding:1.1rem 1.25rem 3rem;flex:1}

    /* Category section */
    .category-section{margin-bottom:2rem}
    .category-title{font-size:.82rem;font-weight:600;text-transform:uppercase;letter-spacing:.06em;color:var(--text-2);margin:0 0 .75rem;padding-bottom:.45rem;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:.5rem}
    .cat-count{font-family:var(--mono);background:var(--surface);border:1px solid var(--border);color:var(--text-2);font-size:.69rem;font-weight:500;padding:.08rem .42rem;border-radius:999px}

    /* Grid view */
    .cards-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(276px,1fr));gap:.85rem}
    .card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-md);text-decoration:none;color:var(--text);display:flex;flex-direction:column;transition:border-color .15s,box-shadow .15s,transform .15s;overflow:hidden;box-shadow:var(--shadow-xs)}
    .card:hover{transform:translateY(-2px);border-color:var(--primary);box-shadow:var(--shadow-sm)}
    .card:focus-visible{outline:2px solid var(--primary);outline-offset:2px}
    .card-header{padding:.95rem 1rem .45rem;display:flex;align-items:flex-start;gap:.7rem}
    .card-icon{width:34px;height:34px;border-radius:var(--radius-sm);background:var(--bg);border:1px solid var(--border-soft);color:var(--primary);display:flex;align-items:center;justify-content:center;flex-shrink:0}
    .card-title{font-weight:600;font-size:.92rem;color:var(--text);line-height:1.3;padding-top:.1rem}
    .card-body{padding:0 1rem .95rem;flex:1;display:flex;flex-direction:column;gap:.55rem}
    .card-desc{font-size:.81rem;color:var(--text-2);line-height:1.45;flex:1;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
    mark{background:#fff8c5;color:#1f2328;border-radius:2px;padding:0 2px}
    .score-bar{height:2px;border-radius:1px;background:var(--primary);opacity:.7;transition:width .25s}
    .card-meta{display:flex;align-items:center;justify-content:space-between;gap:.4rem;flex-wrap:wrap;padding-top:.45rem;border-top:1px solid var(--border-soft)}
    .card-cat{background:var(--bg);border:1px solid var(--border-soft);color:var(--text-2);padding:.12rem .48rem;border-radius:4px;font-weight:500;font-size:.7rem;white-space:nowrap}
    .card-info{display:flex;align-items:center;gap:.5rem;font-family:var(--mono);font-size:.68rem;color:var(--text-3)}

    /* SHA-512 fingerprint */
    .card-fingerprint{display:inline-flex;align-items:center;gap:.35rem;font-size:.66rem;color:var(--text-3);font-family:var(--mono);background:var(--surface-2);border:1px solid var(--border-soft);border-radius:4px;padding:.18rem .42rem;cursor:pointer;transition:border-color .15s,color .15s,background .15s;align-self:flex-start}
    .card-fingerprint:hover{border-color:var(--primary);color:var(--primary);background:var(--primary-soft)}
    .card-fingerprint.copied{border-color:var(--ok);color:var(--ok);background:var(--ok-soft)}
    .card-fingerprint svg{width:11px;height:11px;flex-shrink:0}

    /* List view (Doxygen-style index) */
    body.view-list .cards-grid{display:flex;flex-direction:column;gap:0;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-md);overflow:hidden}
    body.view-list .card{flex-direction:row;align-items:center;border:0;border-bottom:1px solid var(--border-soft);border-radius:0;box-shadow:none;padding:.55rem .9rem;gap:.75rem}
    body.view-list .card:last-child{border-bottom:0}
    body.view-list .card:hover{transform:none;background:var(--surface-2);box-shadow:none}
    body.view-list .card-header{padding:0;min-width:240px;max-width:300px;align-items:center}
    body.view-list .card-icon{width:28px;height:28px}
    body.view-list .card-title{font-size:.86rem;padding-top:0}
    body.view-list .card-body{padding:0;flex-direction:row;align-items:center;gap:1rem;min-width:0}
    body.view-list .card-desc{-webkit-line-clamp:1;font-size:.79rem;min-width:0}
    body.view-list .card-meta{border-top:0;padding-top:0;flex-shrink:0;gap:.6rem}
    body.view-list .card-fingerprint{display:none}
    body.view-list .score-bar{display:none}

    /* No results */
    .no-results{text-align:center;padding:4rem 1rem;color:var(--text-2);background:var(--surface);border:1px dashed var(--border);border-radius:var(--radius-md)}
    .no-results svg{margin-bottom:.75rem;color:var(--text-3)}

    /* Back to top */
    #btt{position:fixed;bottom:1.5rem;right:1.5rem;width:38px;height:38px;border-radius:var(--radius-sm);background:var(--surface);color:var(--text);border:1px solid var(--border);cursor:pointer;display:flex;align-items:center;justify-content:center;box-shadow:var(--shadow-sm);opacity:0;visibility:hidden;transition:all .15s}
    #btt.show{opacity:1;visibility:visible}
    #btt:hover{border-color:var(--primary);color:var(--primary)}

    /* Footer */
    footer{background:var(--surface);border-top:1px solid var(--border);text-align:center;padding:1rem 1.25rem;font-size:.78rem;color:var(--text-3)}
    footer a{color:var(--primary);text-decoration:none;font-weight:500}
    footer a:hover{text-decoration:underline}

    @media(prefers-reduced-motion:reduce){*{transition-duration:.01ms!important}}
    @media(max-width:720px){
      .header-inner{align-items:flex-start}
      .stat-item{align-items:flex-start}
      .stat-sep{display:none}
      body.view-list .card{flex-direction:column;align-items:flex-start;gap:.35rem}
      body.view-list .card-header{max-width:none;min-width:0}
      body.view-list .card-body{flex-direction:column;align-items:flex-start;gap:.35rem;width:100%}
    }
  </style>
</head>
<body>
<header>
  <div class="header-inner">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
      </div>
      <div>
        <h1>Simple Utility App Suite</h1>
        <p class="subtitle">Vitrine técnica de utilitários HTML independentes — Rafael Passos Domingues</p>
      </div>
    </div>
    <div class="hero-stats" id="heroStats">
      <div class="stat-item"><strong id="countProjects">—</strong><span>projetos</span></div>
      <div class="stat-sep"></div>
      <div class="stat-item"><strong id="countCategories">—</strong><span>categorias</span></div>
      <div class="stat-sep"></div>
      <div class="stat-item"><strong id="buildDate">—</strong><span>build</span></div>
    </div>
  </div>
</header>

<div class="toolbar">
  <div class="controls">
    <div class="search-wrap" role="search">
      <span class="search-icon" aria-hidden="true">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      </span>
      <input type="search" id="searchInput" placeholder="Buscar projetos por título, descrição ou categoria…" aria-label="Buscar projetos">
      <kbd class="search-kbd">/</kbd>
      <button class="clear-btn" id="clearSearch" aria-label="Limpar busca">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
      </button>
    </div>
    <select id="sortSelect" aria-label="Ordenar por">
      <option value="relevance">Relevância (BM25)</option>
      <option value="date">Mais recentes</option>
      <option value="name">Nome (A–Z)</option>
      <option value="size">Tamanho</option>
    </select>
    <div class="view-toggle" role="group" aria-label="Modo de visualização">
      <button class="view-btn active" id="viewGrid" title="Grade" aria-label="Visualizar em grade">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
      </button>
      <button class="view-btn" id="viewList" title="Lista" aria-label="Visualizar em lista">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>
      </button>
    </div>
  </div>
  <div class="pill-tabs" id="pillTabs" role="tablist" aria-label="Filtrar por categoria">
    <button class="pill active" data-cat="" role="tab" aria-selected="true">Todos</button>
  </div>
  <div class="stats-bar" id="statsBar" aria-live="polite">
    <span id="statsText"></span>
    <span class="bm25-badge">Okapi BM25</span>
  </div>
</div>

<main class="container" id="projectsContainer" aria-label="Projetos"></main>

<button id="btt" aria-label="Voltar ao topo" title="Voltar ao topo">
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/></svg>
</button>

<footer>
  <p>2026 <a href="https://github.com/passosdomingues" target="_blank" rel="noopener noreferrer">Rafael Passos Domingues</a> · Simple Utility App Suite</p>
</footer>

<script>
""")
            # Injetar BASE_URL, ICONS_SVG e array projects
            f.write(f"  const BASE_URL = '{BASE_URL}';\n")
            f.write("  const ICONS = ")
            json.dump(ICONS_SVG, f, ensure_ascii=False)
            f.write(";\n")
            f.write("  const projects = ")
            json.dump(projects_js_list, f, ensure_ascii=False, indent=2)
            f.write(";\n\n")

            # Javascript BM25 + UI (somente modo claro, zero emojis)
            f.write(r"""  const ICON_LOCK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';
  const ICON_CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';

  /* ── BM25 ENGINE ─────────────────────────────────────────── */
  const BM25 = (() => {
    const K1 = 1.5, B = 0.75;
    const SW = new Set("de a o que e do da em um para com uma os no se na por mais as dos como mas foi ao ele das tem à seu sua ou ser quando muito há nos já também só pelo pela até isso ela entre era depois sem mesmo aos ter seus quem nas me esse eles estão você tinha foram essa num nem suas meu às minha têm numa pelos pelas este del te lo".split(" "));

    function tok(t) {
      return t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"")
        .replace(/[^a-z0-9\s]/g," ").split(/\s+/).filter(w => w.length > 2 && !SW.has(w));
    }

    const N = projects.length;
    const tfs = [], lens = [];
    const df = {};

    projects.forEach(p => {
      const tokens = tok([p.title, p.description, p.category].join(" "));
      lens.push(tokens.length);
      const freq = {};
      tokens.forEach(w => { freq[w] = (freq[w]||0)+1; });
      tfs.push(freq);
      Object.keys(freq).forEach(w => { df[w] = (df[w]||0)+1; });
    });
    const avgdl = N ? lens.reduce((a,b)=>a+b,0) / N : 1;

    function score(qTokens, i) {
      let s = 0;
      const freq = tfs[i], dl = lens[i];
      qTokens.forEach(w => {
        if (!freq[w]) return;
        const idf = Math.log((N-(df[w]||0)+0.5)/((df[w]||0)+0.5)+1);
        const tf = freq[w]*(K1+1)/(freq[w]+K1*(1-B+B*dl/avgdl));
        s += idf * tf;
      });
      return s;
    }

    function search(query) {
      const qt = tok(query);
      if (!qt.length) return projects.map((p,i)=>({...p,score:0,idx:i}));
      return projects
        .map((p,i) => ({...p, score: score(qt,i), idx:i}))
        .filter(r => r.score > 0)
        .sort((a,b) => b.score - a.score);
    }

    return { search, tok };
  })();

  /* ── HIGHLIGHT ────────────────────────────────────────────── */
  function hl(text, tokens) {
    if (!tokens.length) return text;
    const re = new RegExp(`(${tokens.map(t=>t.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).join("|")})`, "gi");
    return text.replace(re,"<mark>$1</mark>");
  }

  /* ── INIT ────────────────────────────────────────────────── */
  const allCats = [...new Set(projects.map(p=>p.category))].sort();
  const pillTabs = document.getElementById("pillTabs");
  let activeCat = "";

  allCats.forEach(c => {
    const btn = document.createElement("button");
    btn.className = "pill";
    btn.dataset.cat = c;
    btn.setAttribute("role","tab");
    btn.setAttribute("aria-selected","false");
    btn.textContent = c;
    pillTabs.appendChild(btn);
  });

  pillTabs.addEventListener("click", e => {
    const pill = e.target.closest(".pill");
    if (!pill) return;
    activeCat = pill.dataset.cat;
    pillTabs.querySelectorAll(".pill").forEach(p => {
      p.classList.toggle("active", p.dataset.cat === activeCat);
      p.setAttribute("aria-selected", String(p.dataset.cat === activeCat));
    });
    render(allResults);
  });

  const searchInput = document.getElementById("searchInput");
  const clearBtn = document.getElementById("clearSearch");
  const sortSelect = document.getElementById("sortSelect");
  const container = document.getElementById("projectsContainer");
  const statsText = document.getElementById("statsText");
  const btt = document.getElementById("btt");
  const viewGridBtn = document.getElementById("viewGrid");
  const viewListBtn = document.getElementById("viewList");

  function setView(mode) {
    const list = mode === "list";
    document.body.classList.toggle("view-list", list);
    viewGridBtn.classList.toggle("active", !list);
    viewListBtn.classList.toggle("active", list);
    try { localStorage.setItem("suasView", mode); } catch (_) {}
  }
  try { setView(localStorage.getItem("suasView") === "list" ? "list" : "grid"); } catch (_) {}
  viewGridBtn.addEventListener("click", () => setView("grid"));
  viewListBtn.addEventListener("click", () => setView("list"));

  /* Hero stats */
  document.getElementById("countProjects").textContent = projects.length;
  document.getElementById("countCategories").textContent = allCats.length;
  document.getElementById("buildDate").textContent = new Date().toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"});

  function maxScore(results) { return results.reduce((m,r)=>Math.max(m,r.score),0)||1; }

  function render(results) {
    container.innerHTML = "";
    const query = searchInput.value.trim();
    const qTokens = query.length >= 2 ? BM25.tok(query) : [];
    const sort = sortSelect.value;

    let filtered = activeCat ? results.filter(r=>r.category===activeCat) : results;

    if (sort === "date") filtered = [...filtered].sort((a,b) => b.mtime - a.mtime);
    else if (sort === "name") filtered = [...filtered].sort((a,b) => a.title.localeCompare(b.title));
    else if (sort === "size") filtered = [...filtered].sort((a,b) => {
      const parseSize = s => { if(!s) return 0; const n=parseInt(s); return s.includes("MB")?n*1e6:s.includes("KB")?n*1e3:n; };
      return parseSize(b.size) - parseSize(a.size);
    });

    statsText.textContent = `${filtered.length} de ${projects.length} projetos · ${allCats.length} categorias${query ? ` · busca: "${query}"` : ""}`;

    if (!filtered.length) {
      container.innerHTML = `<div class="no-results">
        <svg width="42" height="42" fill="none" stroke="currentColor" stroke-width="1.5" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>
        <p>Nenhum projeto encontrado para <strong>"${query}"</strong>.</p>
        <p style="font-size:.82rem;margin-top:.35rem">Tente outros termos ou limpe a busca.</p>
      </div>`;
      return;
    }

    const maxS = query ? maxScore(filtered) : 1;
    const byCategory = {};
    filtered.forEach(p => { (byCategory[p.category]??=[]).push(p); });

    Object.keys(byCategory).sort().forEach(cat => {
      const sec = document.createElement("section");
      sec.className = "category-section";
      const h2 = document.createElement("h2");
      h2.className = "category-title";
      h2.innerHTML = `${cat}<span class="cat-count">${byCategory[cat].length}</span>`;
      sec.appendChild(h2);
      const grid = document.createElement("div");
      grid.className = "cards-grid";

      byCategory[cat].forEach(proj => {
        const a = document.createElement("a");
        a.className = "card";
        a.href = proj.path;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.setAttribute("aria-label", `${proj.title} — abre em nova aba`);
        a.setAttribute("data-id", proj.id);

        const hlTitle = hl(proj.title, qTokens);
        const hlDesc = hl(proj.description, qTokens);
        const scoreWidth = query && proj.score > 0 ? Math.round((proj.score/maxS)*100) : 0;
        const sha = proj.sha512Short || "";
        const size = proj.size || "";
        const svg = ICONS[proj.icon] || ICONS.app;

        a.innerHTML = `
          <div class="card-header">
            <div class="card-icon" aria-hidden="true">${svg}</div>
            <div class="card-title">${hlTitle}</div>
          </div>
          <div class="card-body">
            <div class="card-desc">${hlDesc}</div>
            ${scoreWidth > 0 ? `<div class="score-bar" style="width:${scoreWidth}%" title="Relevância BM25: ${proj.score.toFixed(2)}"></div>` : ""}
            <div class="card-meta">
              <span class="card-cat">${proj.category}</span>
              <span class="card-info"><span>${size}</span><span>${proj.lastModified}</span></span>
            </div>
            ${sha ? `<button class="card-fingerprint" type="button" title="SHA-512: ${proj.sha512||sha} — clique para copiar" data-hash="${proj.sha512||sha}" data-short="${sha}" aria-label="Copiar SHA-512">${ICON_LOCK}<span>${sha}</span></button>` : ""}
          </div>`;
        grid.appendChild(a);
      });

      sec.appendChild(grid);
      container.appendChild(sec);
    });
  }

  container.addEventListener("click", e => {
    const fp = e.target.closest(".card-fingerprint");
    if (!fp) return;
    e.preventDefault();
    e.stopPropagation();
    const full = fp.dataset.hash, short = fp.dataset.short;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(full).then(() => {
        fp.classList.add("copied");
        fp.innerHTML = `${ICON_CHECK}<span>copiado</span>`;
        setTimeout(() => {
          fp.classList.remove("copied");
          fp.innerHTML = `${ICON_LOCK}<span>${short}</span>`;
        }, 1200);
      });
    }
  });

  let allResults = projects.map((p,i) => ({...p, score:0, idx:i}));
  render(allResults);

  let debounce;
  searchInput.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      const q = searchInput.value.trim();
      allResults = q.length >= 2 ? BM25.search(q) : projects.map((p,i)=>({...p,score:0,idx:i}));
      render(allResults);
    }, 150);
  });

  clearBtn.addEventListener("click", () => { searchInput.value = ""; allResults = projects.map((p,i)=>({...p,score:0,idx:i})); render(allResults); searchInput.focus(); });
  sortSelect.addEventListener("change", () => render(allResults));

  document.addEventListener("keydown", e => {
    if (e.key === "/" && document.activeElement !== searchInput && !["INPUT","TEXTAREA","SELECT"].includes(document.activeElement.tagName)) {
      e.preventDefault(); searchInput.focus();
    } else if (e.key === "Escape" && document.activeElement === searchInput && searchInput.value) {
      clearBtn.click();
    }
  });

  window.addEventListener("scroll", () => { btt.classList.toggle("show", window.scrollY > 350); });
  btt.addEventListener("click", () => window.scrollTo({top:0,behavior:"smooth"}));
</script>
</body>
</html>
""")
        log("SUCCESS", "'site/main.html' gerado com sucesso.")
    except Exception as e:
        die(f"Erro ao salvar arquivo index HTML: {e}")


def executar_deploy(repo_path):
    log("INFO", "Iniciando processo de deploy...")
    
    # 1. Obter branch atual
    current_branch = run_git(["git", "branch", "--show-current"], cwd=repo_path, capture=True).strip()
    log("INFO", f"Branch atual: '{current_branch}'")
    
    # 2. Verificar modificações pendentes no working tree
    status_output = run_git(["git", "status", "--porcelain"], cwd=repo_path, capture=True).strip()
    has_changes = len(status_output) > 0
    
    stashed = None
    try:
        if has_changes:
            log("WARN", "Alterações não commitadas detectadas — fazendo stash automático...")
            stash_before = run_git(
                ["git", "stash", "list", "--format=%H"], cwd=repo_path, capture=True
            ).splitlines()
            stash_message = (
                "auto-stash antes do deploy do site "
                f"{datetime.now().isoformat(timespec='microseconds')}"
            )
            run_git(
                ["git", "stash", "push", "--include-untracked", "-m", stash_message],
                cwd=repo_path,
            )
            stash_after = run_git(
                ["git", "stash", "list", "--format=%H"], cwd=repo_path, capture=True
            ).splitlines()
            if stash_after and (not stash_before or stash_after[0] != stash_before[0]):
                stashed = stash_after[0]

            remaining_changes = run_git(
                ["git", "status", "--porcelain"], cwd=repo_path, capture=True
            ).strip()
            if remaining_changes:
                raise RuntimeError(
                    "Não foi possível guardar todas as alterações locais antes do deploy."
                )

        log("INFO", "Buscando atualizações do remoto (fetch)...")
        run_git(["git", "fetch", "origin"], cwd=repo_path)

        # 3. Mudar para a branch de deploy
        log("INFO", f"Fazendo checkout para a branch '{BRANCH}'...")
        # Verificar se a branch gh-pages existe localmente
        branches = run_git(["git", "branch", "--list", BRANCH], cwd=repo_path, capture=True).strip()
        
        if not branches:
            # Tentar criar a partir de origin/gh-pages ou criar órfã
            remote_branches = run_git(["git", "branch", "-r", "--list", f"origin/{BRANCH}"], cwd=repo_path, capture=True).strip()
            if remote_branches:
                log("INFO", f"Criando branch '{BRANCH}' a partir de 'origin/{BRANCH}'...")
                run_git(["git", "checkout", "-b", BRANCH, f"origin/{BRANCH}"], cwd=repo_path)
            else:
                log("WARN", f"Branch '{BRANCH}' não existe no remoto. Criando branch órfã...")
                run_git(["git", "checkout", "--orphan", BRANCH], cwd=repo_path)
                run_git(["git", "rm", "-rf", "."], cwd=repo_path)
                run_git(["git", "commit", "--allow-empty", "-m", f"Inicialização do branch {BRANCH}"], cwd=repo_path)
        else:
            run_git(["git", "checkout", BRANCH], cwd=repo_path)
            # Pull updates
            try:
                run_git(["git", "pull", "--rebase", "--autostash", "origin", BRANCH], cwd=repo_path)
            except Exception as e:
                log("WARN", f"Pull rebase falhou, continuando assim mesmo: {e}")

        # 4. Trazer a pasta utilities de main para a branch gh-pages
        log("INFO", "Atualizando a pasta 'utilities' a partir da branch main...")
        try:
            run_git(["git", "checkout", "main", "--", "utilities/"], cwd=repo_path)
        except Exception as e:
            log("WARN", f"Não foi possível fazer o checkout de utilities da branch main (talvez o repositório seja novo): {e}")

        # 5. Compilar o site na branch gh-pages
        build_site(repo_path)

        # 6. Commitar e fazer push das mudanças
        status_dest = run_git(["git", "status", "--porcelain", "site", "utilities"], cwd=repo_path, capture=True).strip()
        if not status_dest:
            log("SUCCESS", "Nenhuma alteração detectada na compilação do site. Nada a commitar.")
            return

        if args.dry_run:
            log("WARN", "Modo dry-run ativo — commit e push não realizados.")
            print(status_dest)
            return

        log("INFO", "Adicionando arquivos modificados ao Git...")
        run_git(["git", "add", "utilities/", "site/"], cwd=repo_path)
        
        msg = f"Atualiza site — {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        log("INFO", f"Criando commit: '{msg}'")
        run_git(["git", "commit", "-m", msg], cwd=repo_path)

        log("INFO", f"Enviando alterações para origin/{BRANCH}...")
        run_git(["git", "push", "origin", BRANCH], cwd=repo_path)

        log("SUCCESS", "Deploy realizado com sucesso!")
        log("SUCCESS", f"→ {SITE_URL}")

    finally:
        # Retornar para a branch de trabalho original
        log("INFO", f"Retornando para a branch original '{current_branch}'...")
        run_git(["git", "checkout", current_branch], cwd=repo_path)
        
        if stashed:
            log("INFO", "Restaurando alterações locais do stash...")
            try:
                stash_entries = run_git(
                    ["git", "stash", "list", "--format=%H"], cwd=repo_path, capture=True
                ).splitlines()
                stash_index = stash_entries.index(stashed)
                run_git(
                    ["git", "stash", "pop", f"stash@{{{stash_index}}}"], cwd=repo_path
                )
            except Exception as e:
                log("WARN", f"Não foi possível fazer stash pop automaticamente (pode haver conflitos): {e}")


def main():
    global args
    parser = argparse.ArgumentParser(description="Compila e gerencia a vitrine WebApp Showcase.")
    parser.add_argument("-q", "--quiet", action="store_true", help="Modo silencioso (suprime mensagens de INFO)")
    parser.add_argument("--dry-run", action="store_true", help="Simula o deploy sem commitar ou enviar")
    
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--no-git", action="store_true", help="Realiza apenas a compilação local (sem comandos Git)")
    group.add_argument("--deploy", action="store_true", help="Executa o deploy automático na branch gh-pages")

    args = parser.parse_args()

    # Identificar diretório raiz do repositório (diretório pai deste script)
    repo_path = Path(__file__).resolve().parent
    
    log("INFO", "═══════════════════════════════════════════")
    log("INFO", f"  update_site.py — vitrine WebApp Showcase")
    log("INFO", "═══════════════════════════════════════════")

    verificar_dependencias()

    if args.deploy:
        executar_deploy(repo_path)
    else:
        # Padrão ou --no-git roda apenas build local
        if not args.no_git:
            log("INFO", "Dica: Use '--deploy' para publicar ou '--no-git' para rodar localmente.")
        build_site(repo_path)

    log("SUCCESS", "Processo concluído com sucesso! 🚀")


if __name__ == "__main__":
    main()
