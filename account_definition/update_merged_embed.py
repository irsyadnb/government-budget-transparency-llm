#!/usr/bin/env python3
"""
update_merged_embed.py
One-off helper to embed markdown bodies into account_definition/merged.json.
Behavior:
 - Reads all `*.md` files in the same folder (excluding `template.md` if present).
 - Strips YAML frontmatter (delimited by leading and trailing '---') from each file.
 - Matches each markdown to an object in `merged.json` by `kode_unik`, by the MD filename (stem), or by the id suffix (APBD::NAME).
 - Sets/overwrites the `embed_text` field of the matched object to the full markdown body (frontmatter removed).
 - If a markdown file doesn't match any object, it will append a new object using `example.json` as a template (if available) or a minimal skeleton.
 - Writes a safe temporary file and replaces `merged.json` atomically.
 - Validates the resulting JSON by reloading it.

Usage:
    python3 account_definition/update_merged_embed.py

Note: This script is intended to be run locally in this workspace. It does not make network calls.
"""

from pathlib import Path
import json
import re
import sys

HERE = Path(__file__).resolve().parent
MD_DIR = HERE
MERGED = MD_DIR / 'merged.json'
EXAMPLE = MD_DIR / 'example.json'

if not MERGED.exists():
    print('Error: merged.json not found in', MD_DIR)
    sys.exit(2)

# load merged.json
with MERGED.open('r', encoding='utf-8') as f:
    try:
        merged = json.load(f)
    except Exception as e:
        print('Error parsing merged.json:', e)
        sys.exit(2)

# build lookup
lookup = {}
for idx, obj in enumerate(merged):
    kandidats = set()
    kode_unik = obj.get('kode_unik')
    if kode_unik:
        kandidats.add(str(kode_unik))
    obj_id = obj.get('id', '')
    if '::' in obj_id:
        kandidats.add(obj_id.split('::')[-1])
    # also include id raw
    if obj_id:
        kandidats.add(obj_id)
    for k in kandidats:
        lookup[k] = idx

# load example template if present
example_template = None
if EXAMPLE.exists():
    try:
        with EXAMPLE.open('r', encoding='utf-8') as f:
            ex = json.load(f)
            if isinstance(ex, list) and ex:
                example_template = ex[0]
            elif isinstance(ex, dict):
                example_template = ex
    except Exception:
        example_template = None

# prepare frontmatter regex
frontmatter_re = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n", re.S)


def parse_frontmatter_block(block: str) -> dict:
    """Very small YAML-ish parser tailored to the frontmatter structure used here.
    Supports simple key: value, quoted values, nested mappings by indentation and
    simple lists starting with '- '. Not a full YAML parser but sufficient for
    the project's frontmatter patterns.
    """
    out = {}
    stack = [(0, out)]
    for raw_line in block.splitlines():
        # skip empty lines
        if not raw_line.strip():
            continue
        # determine indent (spaces)
        indent = len(raw_line) - len(raw_line.lstrip(' '))
        line = raw_line.strip()
        # list item
        if line.startswith('- '):
            val = line[2:].strip()
            # attach to the most recent mapping key that has a list or create one
            cur = stack[-1][1]
            # try to find the last key inserted in cur
            if isinstance(cur, dict):
                # if there's no key to attach to, ignore
                # find the last key which is a list
                list_key = None
                for k in reversed(list(cur.keys())):
                    if isinstance(cur[k], list):
                        list_key = k
                        break
                if list_key is None:
                    # fallback: create a generic list key
                    cur.setdefault('list', [])
                    cur['list'].append(val)
                else:
                    cur[list_key].append(_cast_value(val))
            else:
                # current container is a list
                cur.append(_cast_value(val))
            continue
        # key: value
        if ':' in line:
            k, v = line.split(':', 1)
            k = k.strip()
            v = v.strip()
            # determine parent based on indent
            while stack and indent < stack[-1][0]:
                stack.pop()
            parent = stack[-1][1]
            if v == '':
                # start a nested mapping
                parent[k] = {}
                stack.append((indent + 2, parent[k]))
            else:
                parent[k] = _cast_value(v)
            continue
        # otherwise ignore
    return out


def _cast_value(v: str):
    # remove surrounding quotes if present
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        v = v[1:-1]
    # try int
    try:
        if v.isdigit():
            return int(v)
    except Exception:
        pass
    return v

md_files = sorted([p for p in MD_DIR.glob('*.md') if p.name != 'merged.json' and p.name != 'example.json'])
processed = 0
updated = 0
created = 0
errors = []

for p in md_files:
    name = p.stem
    try:
        text = p.read_text(encoding='utf-8')
    except Exception as e:
        errors.append(f'Error reading {p}: {e}')
        continue
    m = frontmatter_re.match(text)
    fm = {}
    if m:
        fm_block = m.group(1)
        try:
            fm = parse_frontmatter_block(fm_block)
        except Exception:
            fm = {}
        body = text[m.end():]
    else:
        body = text
    # Find candidate index
    idx = None
    # exact filename
    if name in lookup:
        idx = lookup[name]
    # try kode_unik style (again) - keep for clarity
    if idx is None and name in lookup:
        idx = lookup[name]
    # try with hyphens/underscores variation
    if idx is None:
        alt = name.replace('-', '_')
        if alt in lookup:
            idx = lookup[alt]
    # try by kode_unik equals text in kode_unik
    if idx is None:
        for k, i in lookup.items():
            if k == name or k == alt:
                idx = i
                break
    if idx is None:
        # create new object from template or minimal skeleton
        if example_template:
            newobj = json.loads(json.dumps(example_template))
            # ensure basic ids
            newobj['id'] = f'APBD::{name}'
            newobj['kode_unik'] = name
        else:
            newobj = {
                'id': f'APBD::{name}',
                'kode_unik': name,
                'level': '',
                'kategori': '',
                'hierarki': {'L1': {'kode':'','nama':''}, 'L2': {'kode':'','nama':''}, 'L3': {'kode':'','nama':''}},
                'relasi': {'jalur':'','induk':{'kode':'','nama':''}, 'anak':[]},
                'status_definisi':'', 'alias':[], 'istilah_awam':[], 'keywords':[], 'nilai_di_basis_data':'',
                'ringkasan_singkat':'', 'definisi_bersih':'', 'cakupan':{'termasuk':[], 'tidak_termasuk':[]},
                'contoh_umum':[], 'sumber':[], 'konflik_dokumen':[], 'ketidakjelasan_tercatat':[],
                'qa': {'kelengkapan_sumber':'','konsistensi':'','komentar':'','confidence':0.0},
                'versi':'', 'provenance':{'dokumen_utama':'','dibuat_oleh':'','dibuat_pada':'','diperbarui_pada':'','checksum_kutipan':''},
            }

        # populate from frontmatter where possible
        if fm:
            if 'kode_unik' in fm:
                newobj['kode_unik'] = fm.get('kode_unik')
            if 'level' in fm:
                newobj['level'] = str(fm.get('level'))
            if 'kategori_utama' in fm:
                newobj['kategori'] = fm.get('kategori_utama')
            if 'nilai_di_basis_data' in fm:
                newobj['nilai_di_basis_data'] = fm.get('nilai_di_basis_data')
            # hierarki
            h = fm.get('hierarki')
            if isinstance(h, dict):
                newobj.setdefault('hierarki', {})
                newobj['hierarki']['L1'] = {'kode': h.get('l1_kode',''), 'nama': h.get('l1_nama','')}
                newobj['hierarki']['L2'] = {'kode': h.get('l2_kode',''), 'nama': h.get('l2_nama','')}
                newobj['hierarki']['L3'] = {'kode': h.get('l3_kode',''), 'nama': h.get('l3_nama','')}
            if 'status_definisi' in fm:
                newobj['status_definisi'] = fm.get('status_definisi')
            q = fm.get('kualitas_data')
            if isinstance(q, dict):
                newobj.setdefault('qa', {})
                if 'kelengkapan_sumber' in q:
                    newobj['qa']['kelengkapan_sumber'] = q.get('kelengkapan_sumber')
                if 'konsistensi' in q:
                    newobj['qa']['konsistensi'] = q.get('konsistensi')

        # always set embed_text to the body
        newobj['embed_text'] = body

        merged.append(newobj)
        lookup[name] = len(merged)-1
        created += 1
        updated += 1
        processed += 1
        continue
    # set embed_text
    try:
        # set embed_text (full body)
        merged[idx]['embed_text'] = body

        # If frontmatter existed, map available fields into the object
        if fm:
            if 'kode_unik' in fm:
                merged[idx]['kode_unik'] = fm.get('kode_unik')
            if 'level' in fm:
                merged[idx]['level'] = str(fm.get('level'))
            if 'kategori_utama' in fm:
                merged[idx]['kategori'] = fm.get('kategori_utama')
            if 'nilai_di_basis_data' in fm:
                merged[idx]['nilai_di_basis_data'] = fm.get('nilai_di_basis_data')
            # hierarki mapping
            h = fm.get('hierarki')
            if isinstance(h, dict):
                merged[idx].setdefault('hierarki', {})
                merged[idx]['hierarki']['L1'] = {'kode': h.get('l1_kode',''), 'nama': h.get('l1_nama','')}
                merged[idx]['hierarki']['L2'] = {'kode': h.get('l2_kode',''), 'nama': h.get('l2_nama','')}
                merged[idx]['hierarki']['L3'] = {'kode': h.get('l3_kode',''), 'nama': h.get('l3_nama','')}
            if 'status_definisi' in fm:
                merged[idx]['status_definisi'] = fm.get('status_definisi')
            q = fm.get('kualitas_data')
            if isinstance(q, dict):
                merged[idx].setdefault('qa', {})
                if 'kelengkapan_sumber' in q:
                    merged[idx]['qa']['kelengkapan_sumber'] = q.get('kelengkapan_sumber')
                if 'konsistensi' in q:
                    merged[idx]['qa']['konsistensi'] = q.get('konsistensi')

        # parse body sections to extract ringkasan and sumber where possible
        # simple heuristic: find headings like '## 1) Ringkasan' and '## 2) Daftar Sumber'
        sec_re = re.compile(r"^##+\s*(.*?)$", re.M)
        sections = []
        headings = list(sec_re.finditer(body))
        for i, h in enumerate(headings):
            start = h.end()
            end = headings[i+1].start() if i+1 < len(headings) else len(body)
            title = h.group(1).strip()
            content = body[start:end].strip()
            sections.append((title, content))
        for title, content in sections:
            t = title.lower()
            if 'ringkasan' in t or 'ringkas' in t:
                merged[idx]['ringkasan_singkat'] = content
                # definisi_bersih: first paragraph
                merged[idx]['definisi_bersih'] = content.split('\n\n')[0].strip()
            if 'daftar sumber' in t or 'daftar sumber' in t.lower() or 'daftar sumber (beri id)' in t.lower():
                # parse lines like - [S1] NAME (desc)
                srcs = []
                for line in content.splitlines():
                    line = line.strip()
                    if line.startswith('- [') and ']' in line:
                        m = re.match(r'- \[(S[0-9A-Za-z_-]+)\]\s*(.*)', line)
                        if m:
                            sid = m.group(1)
                            dok = m.group(2).strip()
                            srcs.append({'id': sid, 'dokumen': dok})
                    elif line.startswith('- '):
                        dok = line[2:].strip()
                        srcs.append({'dokumen': dok})
                if srcs:
                    merged[idx]['sumber'] = srcs
        updated += 1
    except Exception as e:
        errors.append(f'Error setting embed_text for {p}: {e}')
    processed += 1

# write safely
try:
    tmp = MERGED.with_suffix('.json.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(merged, f, ensure_ascii=False, indent=4)
    tmp.replace(MERGED)
except Exception as e:
    print('Error writing merged.json:', e)
    sys.exit(3)

# validate
try:
    with MERGED.open('r', encoding='utf-8') as f:
        _ = json.load(f)
    valid = True
except Exception as e:
    valid = False
    errors.append(f'Validation error after write: {e}')

print('\nSummary:')
print('  markdown files processed:', processed)
print('  objects updated:', updated)
print('  objects created:', created)
print('  merged.json valid:', valid)
print('  size (bytes):', MERGED.stat().st_size if MERGED.exists() else -1)
if errors:
    print('\nErrors:')
    for e in errors:
        print(' -', e)

if errors:
    sys.exit(1)
else:
    sys.exit(0)
