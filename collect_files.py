#!/usr/bin/env python3
import argparse, csv, os, re, time, zipfile
from pathlib import Path
from urllib.parse import urlparse
import requests

EXT_LANG = {
    '.py':'Python', '.js':'JavaScript', '.jsx':'JavaScript', '.ts':'TypeScript', '.tsx':'TypeScript',
    '.sql':'SQL', '.sh':'Bash/Shell', '.bash':'Bash/Shell', '.zsh':'Bash/Shell',
    '.java':'Java', '.go':'Go', '.rs':'Rust', '.rb':'Ruby', '.php':'PHP'
}
MAX_SIZE = 180_000
DEFAULT_MIN_NONBLANK_LINES = 301

def gh_headers():
    h = {'Accept': 'application/vnd.github+json', 'User-Agent':'code-cot-materials-builder'}
    tok = os.environ.get('GITHUB_TOKEN')
    if tok: h['Authorization'] = f'Bearer {tok}'
    return h

def parse_repo(url):
    p = urlparse(url).path.strip('/').split('/')
    return p[0], p[1]

def api_get(url):
    r = requests.get(url, headers=gh_headers(), timeout=30)
    if r.status_code == 403:
        print('Rate limit or permission problem:', r.text[:200])
        raise SystemExit(2)
    r.raise_for_status()
    return r.json()

def classify(path, text):
    low = (path + '\n' + text[:5000]).lower()
    ext = Path(path).suffix.lower()
    lang = EXT_LANG.get(ext, 'Other')
    if re.search(r'class\s+\w+|interface\s+\w+', text): form = 'Module/Class-based'
    elif re.search(r'def\s+\w+|function\s+\w+|=>', text): form = 'Function-based'
    else: form = 'Script'
    if any(k in low for k in ['test', 'assert', 'pytest', 'unittest', 'junit', 'spec.']): content, context = 'Testing/Validation', 'Testing/Validation'
    elif any(k in low for k in ['select ', 'group by', 'order by', 'sqlalchemy', 'orm', 'queryset', 'transaction']): content, context = 'SQL/DB Logic', 'Application Function'
    elif any(k in low for k in ['docker', 'kubernetes', 'ci/', 'github/workflows', 'deploy', 'terraform']): content, context = 'Deployment/Environment', 'Deployment/Environment'
    elif any(k in low for k in ['react', 'component', 'render(', 'html', 'css', 'jsx', 'tsx']): content, context = 'UI / Interface', 'Application Function'
    elif any(k in low for k in ['dataframe', 'read_csv', 'json.load', 'etl', 'spark', 'pandas']): content, context = 'Data Processing', 'Application Function'
    elif any(k in low for k in ['schema', 'create table', 'protobuf', 'message ', 'interface ', 'type ']): content, context = 'Data Definition/Schema', 'Data Definition/Schema'
    else: content, context = 'Algorithm/Computation', 'Application Function'
    if any(k in low for k in ['django/db/models/sql', 'sqlcompiler', 'compiler.py', 'framework', 'core']):
        context = 'Framework Core Patch'
    return form, content, lang, context

def safe_name(repo, path, idx):
    return re.sub(r'[^A-Za-z0-9_.-]+','_', f'{idx:05d}_{repo}_{path}')[:220]

def existing_file_key(repo, path):
    return re.sub(r'[^A-Za-z0-9_.-]+','_', f'{repo}_{path}')[:214]

def load_resume_state(out, files):
    manifest_path = out/'manifest.csv'
    manifest = []
    seen_urls = set()
    seen_files = set()
    max_idx = 0
    if manifest_path.exists():
        with open(manifest_path, newline='', encoding='utf-8') as f:
            for row in csv.DictReader(f):
                manifest.append(row)
                if row.get('source_url'):
                    seen_urls.add(row['source_url'])
                local_file = row.get('local_file', '')
                if local_file:
                    seen_files.add(Path(local_file).name[6:])
                try:
                    max_idx = max(max_idx, int(row.get('idx') or 0))
                except ValueError:
                    pass
    manifest_files = {Path(row.get('local_file', '')).name for row in manifest if row.get('local_file')}
    for fpath in files.iterdir():
        if not fpath.is_file():
            continue
        m = re.match(r'^(\d{5})_(.+)$', fpath.name)
        if not m:
            continue
        max_idx = max(max_idx, int(m.group(1)))
        seen_files.add(m.group(2))
        if fpath.name not in manifest_files:
            manifest.append({
                'idx': int(m.group(1)),
                'repo': '',
                'source_url': '',
                'local_file': str(fpath),
                'path': '',
                'form': '',
                'content': '',
                'language': EXT_LANG.get(fpath.suffix.lower(), 'Other'),
                'context': '',
                'size': fpath.stat().st_size,
                'nonblank_lines': '',
            })
    return manifest, seen_urls, seen_files, max_idx

def count_nonblank_lines(text):
    return sum(1 for line in text.splitlines() if line.strip())

def iter_tree(owner, repo, branch='HEAD'):
    meta = api_get(f'https://api.github.com/repos/{owner}/{repo}')
    default_branch = meta.get('default_branch','main') if branch == 'HEAD' else branch
    tree = api_get(f'https://api.github.com/repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1')
    for item in tree.get('tree', []):
        if item.get('type') == 'blob':
            path = item.get('path','')
            ext = Path(path).suffix.lower()
            if ext in EXT_LANG and item.get('size',0) <= MAX_SIZE:
                yield path, item.get('size',0), f'https://raw.githubusercontent.com/{owner}/{repo}/{default_branch}/{path}'

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max-files', type=int, default=5000)
    ap.add_argument('--chunk-size', type=int, default=100)
    ap.add_argument('--out', default='out_code_cot')
    ap.add_argument('--seeds', default='repo_seeds.csv')
    ap.add_argument('--min-nonblank-lines', type=int, default=DEFAULT_MIN_NONBLANK_LINES)
    ap.add_argument('--no-resume', action='store_true', help='ignore existing manifest/files and start a fresh collection')
    args = ap.parse_args()
    out = Path(args.out); files = out/'files'; zips = out/'zips'
    files.mkdir(parents=True, exist_ok=True); zips.mkdir(parents=True, exist_ok=True)
    if args.no_resume:
        manifest, seen_urls, seen_files, idx = [], set(), set(), 0
    else:
        manifest, seen_urls, seen_files, idx = load_resume_state(out, files)
        if idx or manifest:
            print(f'Resuming. existing_files={len(seen_files)} existing_manifest_rows={len(manifest)} next_idx={idx + 1}')
    seeds_path = Path(args.seeds)
    if not seeds_path.exists(): seeds_path = Path(__file__).with_name('repo_seeds.csv')
    with open(seeds_path, newline='', encoding='utf-8') as f:
        seeds = list(csv.DictReader(f))
    for seed in seeds:
        owner, repo = parse_repo(seed['url'])
        print(f'== {owner}/{repo} ==')
        try:
            for path, size, raw in iter_tree(owner, repo):
                if len(manifest) >= args.max_files: break
                try:
                    if raw in seen_urls or existing_file_key(repo, path) in seen_files:
                        continue
                    rr = requests.get(raw, timeout=25)
                    if rr.status_code != 200: continue
                    text = rr.text
                    nonblank_lines = count_nonblank_lines(text)
                    if nonblank_lines < args.min_nonblank_lines:
                        continue
                    form, content, lang, context = classify(path, text)
                    idx += 1
                    fname = safe_name(repo, path, idx)
                    fpath = files/fname
                    fpath.write_text(text, encoding='utf-8', errors='ignore')
                    manifest.append({'idx':idx,'repo':f'{owner}/{repo}','source_url':raw,'local_file':str(fpath),'path':path,'form':form,'content':content,'language':lang,'context':context,'size':len(text),'nonblank_lines':nonblank_lines})
                    seen_urls.add(raw)
                    seen_files.add(existing_file_key(repo, path))
                except Exception as e:
                    continue
        except Exception as e:
            print('skip repo due to error:', e)
        if len(manifest) >= args.max_files: break
    with open(out/'manifest.csv','w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['idx','repo','source_url','local_file','path','form','content','language','context','size','nonblank_lines'])
        w.writeheader(); w.writerows(manifest)
    all_files = sorted(p for p in files.iterdir() if p.is_file())
    for start in range(0, len(all_files), args.chunk_size):
        chunk = all_files[start:start+args.chunk_size]
        zname = zips/f'code_cot_files_{start//args.chunk_size+1:04d}.zip'
        with zipfile.ZipFile(zname, 'w', zipfile.ZIP_DEFLATED) as z:
            for fpath in chunk:
                z.write(fpath, arcname=fpath.name)
        print('wrote', zname)
    print(f'Done. downloaded={len(manifest)} manifest={out/"manifest.csv"} zips={zips}')
if __name__ == '__main__':
    main()
